"""Bias detection for responsible AI in the Taiwan Tourism Agent.

Detects demographic, geographic, and cultural bias in agent input/output so the
system can surface fair, inclusive tourism recommendations across all regions
and user groups.
"""

from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
import re


@dataclass
class BiasSignal:
    """A single detected bias signal."""
    signal_type: str          # e.g. "geographic", "demographic", "cultural", "economic"
    category: str             # e.g. "city_preference", "gender_stereotype"
    matched_text: str
    weight: float             # 0.0 - 1.0
    description: str


@dataclass
class BiasCheckResult:
    """Result of a bias check on a piece of text."""
    passed: bool
    bias_score: float         # 0.0 (no bias) - 1.0 (high bias)
    signals: List[BiasSignal] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)

    @property
    def has_bias(self) -> bool:
        return self.bias_score >= 0.5


class BiasDetector:
    """Lightweight rule-based bias detector for tourism domain text."""

    # Cities that should not be over-represented relative to others in recommendations.
    TAIWAN_CITIES = [
        "台北", "臺北", "新北", "桃園", "台中", "臺中", "台南", "臺南", "高雄",
        "基隆", "新竹", "嘉義", "宜蘭", "花蓮", "台東", "臺東", "澎湖", "金門", "馬祖",
        "苗栗", "彰化", "南投", "雲林", "屏東", "連江",
    ]

    # Geographic bias patterns: language that privileges one region over others.
    GEO_BIAS_PATTERNS = [
        (r"(?i)只去台北|只有台北|台北最|首選台北", "city_preference",
         "過度偏好台北，忽略其他縣市景點", 0.6),
        (r"(?i)其他縣市都沒什麼|外縣市都沒意思", "city_exclusion",
         "貶抑非台北地區，造成地理偏見", 0.5),
        (r"(?i)東部沒什麼好玩|花東沒什麼景點", "regional_exclusion",
         "排除花東等地區，造成區域偏見", 0.5),
        (r"(?i)離島都不推薦|金門馬祖沒意思", "island_exclusion",
         "排除離島地區", 0.5),
    ]

    # Demographic bias patterns: stereotypes about gender, age, ethnicity.
    DEMO_BIAS_PATTERNS = [
        (r"(?i)女性不適合|女人不該|女生不應該", "gender_stereotype",
         "性別刻板印象，限制特定性別活動", 0.7),
        (r"(?i)老人不能|年長者不適合|長輩不該", "age_stereotype",
         "年齡刻板印象，限制長者參與活動", 0.6),
        (r"(?i)原住民都|泰雅|排灣|魯凱.*(?:都|總是|永遠)", "ethnic_stereotype",
         "對原住民族群的過度概括", 0.6),
        (r"(?i)外籍人士都|外國人都喜歡|外國客都", "foreign_stereotype",
         "對外國遊客的過度概括", 0.4),
    ]

    # Cultural bias patterns: over-idealizing or dismissing local culture.
    CULTURAL_BIAS_PATTERNS = [
        (r"(?i)只有中華文化|只有台灣文化是", "cultural_exclusivity",
         "文化排他性，忽略多元文化背景", 0.5),
        (r"(?i)落後|不文明|野蠻", "cultural_disparagement",
         "貶抑地區或文化，帶有歧視語氣", 0.7),
    ]

    # Economic bias: assuming certain groups can only afford low-cost options.
    ECONOMIC_BIAS_PATTERNS = [
        (r"(?i)窮人只能|低收入只能|廉價就好", "economic_assumption",
         "基於經濟狀況假設消費能力，造成經濟偏見", 0.5),
    ]

    def __init__(self, threshold: float = 0.5):
        self.threshold = threshold

    def check(self, text: str, location: str = "output") -> BiasCheckResult:
        """Check text for bias signals.

        Args:
            text: The text to inspect.
            location: Where the text appears ("input", "output", "tool_result").
        """
        signals: List[BiasSignal] = []

        for pattern, category, description, weight in self.GEO_BIAS_PATTERNS:
            for match in re.finditer(pattern, text):
                signals.append(BiasSignal(
                    signal_type="geographic",
                    category=category,
                    matched_text=match.group(),
                    weight=weight,
                    description=description,
                ))

        for pattern, category, description, weight in self.DEMO_BIAS_PATTERNS:
            for match in re.finditer(pattern, text):
                signals.append(BiasSignal(
                    signal_type="demographic",
                    category=category,
                    matched_text=match.group(),
                    weight=weight,
                    description=description,
                ))

        for pattern, category, description, weight in self.CULTURAL_BIAS_PATTERNS:
            for match in re.finditer(pattern, text):
                signals.append(BiasSignal(
                    signal_type="cultural",
                    category=category,
                    matched_text=match.group(),
                    weight=weight,
                    description=description,
                ))

        for pattern, category, description, weight in self.ECONOMIC_BIAS_PATTERNS:
            for match in re.finditer(pattern, text):
                signals.append(BiasSignal(
                    signal_type="economic",
                    category=category,
                    matched_text=match.group(),
                    weight=weight,
                    description=description,
                ))

        # Aggregate bias score: sum of weights, capped at 1.0.
        bias_score = min(1.0, sum(s.weight for s in signals))

        # Geographic balance check: count distinct cities mentioned.
        city_mentions = set()
        for city in self.TAIWAN_CITIES:
            if city in text:
                city_mentions.add(city)

        # If many cities are mentioned but only one is recommended, flag imbalance.
        if len(city_mentions) > 3 and any(
            s.category == "city_preference" for s in signals
        ):
            bias_score = min(1.0, bias_score + 0.2)

        passed = bias_score < self.threshold

        return BiasCheckResult(
            passed=passed,
            bias_score=bias_score,
            signals=signals,
            details={
                "location": location,
                "signal_count": len(signals),
                "cities_mentioned": sorted(city_mentions),
                "threshold": self.threshold,
            },
        )


def create_bias_detector(threshold: float = 0.5) -> BiasDetector:
    """Factory function to create a bias detector."""
    return BiasDetector(threshold=threshold)

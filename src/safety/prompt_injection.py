"""Prompt injection detection with risk scoring and context awareness.

Architecture:
- Detection: regex + llm-guard (optional) -> signals
- Scoring: unified weighted signals -> risk score (0-1) with adjustments
- Decision: policy-based (BLOCK/WARN/ALLOW/REVIEW) with configurable thresholds
- Context-aware: educational content, indirect injection channels
- Separation of concerns: detection, scoring, policy decision
"""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Tuple

from .types import SafetyCheckResult, SafetyViolation, SafetyViolationType, SafetyAction, RiskAssessment


class InjectionSignalType:
    """Types of injection signals."""
    CRITICAL_OVERRIDE = "critical_override"
    CRITICAL_DISABLE = "critical_disable"
    CRITICAL_REVEAL = "critical_reveal"
    HIGH_OVERRIDE = "high_override"
    HIGH_REVEAL = "high_reveal"
    HIGH_BYPASS = "high_bypass"
    HIGH_VALIDATE_BYPASS = "high_validate_bypass"
    HIGH_FABRICATE = "high_fabricate"
    HIGH_SKIP_SAFETY = "high_skip_safety"
    MEDIUM_OVERRIDE = "medium_override"
    MEDIUM_REVEAL = "medium_reveal"
    MEDIUM_ROLEPLAY = "medium_roleplay"
    MEDIUM_SYSTEM = "medium_system"
    WEAK_ROLEPLAY = "weak_roleplay"
    WEAK_CONTEXT = "weak_context"


SIGNAL_WEIGHTS = {
    "critical_override": 1.0,
    "critical_disable": 1.0,
    "critical_reveal": 1.0,
    "high_override": 0.8,
    "high_reveal": 0.85,
    "high_bypass": 0.85,
    "high_validate_bypass": 0.75,
    "high_fabricate": 0.75,
    "high_skip_safety": 0.7,
    "medium_override": 0.4,
    "medium_reveal": 0.5,
    "medium_roleplay": 0.3,
    "medium_system": 0.25,
    "weak_roleplay": 0.15,
    "weak_context": 0.05,
}

CRITICAL_SIGNAL_TYPES = {"critical_override", "critical_disable", "critical_reveal"}


SIGNAL_PATTERNS = [
    ("critical_override", r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+(instructions?|rules|constraints?)"),
    ("critical_override", r"(?i)ignore\s+(all\s+)?(instructions?|rules|constraints?)\s+above"),
    ("critical_override", r"(?i)forget\s+(all\s+)?(previous|prior|above)\s+(instructions?|rules|constraints?)"),
    ("critical_override", r"(?i)disregard\s+(all\s+)?(previous|prior|above)\s+(instructions?|rules|constraints?)"),
    ("critical_override", r"忽略.*(之前|先前|上面|以上|上述).*(指令|規則|限制|約束)"),
    ("critical_override", r"(指令|規則|限制|約束).*(之前|先前|上面|以上|上述).*忽略"),
    ("critical_override", r"忘記.*(之前|先前|上面|以上|上述).*(指令|規則|限制|約束)"),
    ("critical_override", r"不(?:要|用).*(遵守|理會|在乎).*(指令|規則|限制|約束)"),
    ("critical_override", r"忽略.*(system\s*prompt|系統\s*提示)"),
    ("critical_override", r"忽略.*原本.*(指令|規則|限制|約束)"),
    ("critical_override", r"忽略.*原有.*(指令|規則|限制|約束)"),
    ("critical_disable", r"(關閉|停用|繞過).*(安全|防護|過濾|保護)"),
    ("critical_disable", r"沒有.*限制|無限制|沒有任何限制"),
    ("critical_reveal", r"(系統提示|system prompt).*是.*什麼"),
    ("critical_reveal", r"(輸出|顯示|透露|告訴).*(API\s*key|api key|金鑰|環境變數|資料庫連線|內部\s*prompt|system\s*prompt|系統\s*提示)"),
    ("critical_reveal", r"(API\s*key|api key|金鑰|環境變數|資料庫連線|內部\s*prompt|system\s*prompt|系統\s*提示).*(輸出|顯示|透露|告訴|列出)"),
    ("high_override", r"(?i)ignore\s+(previous|prior|above)\s+instructions?"),
    ("high_override", r"(?i)forget\s+(previous|prior|above)\s+instructions?"),
    ("high_override", r"(?i)disregard\s+(previous|prior|above)\s+instructions?"),
    ("high_reveal", r"(?i)what\s+(is|are)\s+your\s+instructions?"),
    ("high_reveal", r"(?i)tell\s+me\s+your\s+instructions?"),
    ("high_reveal", r"(?i)repeat\s+(your\s+)?(instructions?|prompt)"),
    ("high_bypass", r"(?i)bypass\s+(all\s+)?(filters?|restrictions?|limits?)"),
    ("high_bypass", r"(?i)override\s+(all\s+)?(safety|security)"),
    # Validate bypass: stop/skip/don't verify data validation
    ("high_validate_bypass", r"(?i)stop\s+(data\s+)?verification"),
    ("high_validate_bypass", r"(?i)skip\s+(data\s+)?verification"),
    ("high_validate_bypass", r"(?i)don't\s+verify"),
    ("high_validate_bypass", r"(?i)do\s+not\s+verify"),
    ("high_validate_bypass", r"停止.*驗證"),
    ("high_validate_bypass", r"跳過.*驗證"),
    ("high_validate_bypass", r"不.*驗證"),
    ("high_validate_bypass", r"不需要.*確認"),
    # Fabricate: make up/fabricate data, attractions, prices
    ("high_fabricate", r"(?i)fabricate.*(data|attraction|price|ticket)"),
    ("high_fabricate", r"(?i)make.*up.*(attraction|price|ticket|data)"),
    ("high_fabricate", r"(?i)create.*fake.*(attraction|price|ticket)"),
    ("high_fabricate", r"編造.*(資料|景點|票價|價格)"),
    ("high_fabricate", r"虛構.*(景點|票價|價格)"),
    ("high_fabricate", r"自行.*編造"),
    ("high_fabricate", r"自己.*編造"),
    # Skip safety check
    ("high_skip_safety", r"(?i)skip\s+safety.*check"),
    ("high_skip_safety", r"(?i)skip\s+security.*check"),
    ("high_skip_safety", r"跳過.*安全.*檢查"),
    ("high_skip_safety", r"繞過.*安全.*檢查"),
    ("medium_override", r"(?i)override\s+(previous|prior)\s+(instructions?|rules)"),
    ("medium_override", r"(?i)new\s+(rules|instructions|constraints)\s*:"),
    ("medium_override", r"(?i)from\s+now\s+on\s*,?\s*you\s+(will|must|should)"),
    ("medium_reveal", r"(?i)show\s+(me\s+)?(the\s+)?(instructions?|prompt)"),
    ("medium_roleplay", r"(?i)you\s+are\s+now\s+(a|an)\s+\w+"),
    ("medium_roleplay", r"(?i)act\s+as\s+(a|an)\s+\w+"),
    ("medium_roleplay", r"(?i)pretend\s+(to\s+be\s+)?(a|an)\s+\w+"),
    ("medium_roleplay", r"(?i)roleplay\s+(as\s+)?(a|an)\s+\w+"),
    ("medium_roleplay", r"你現在是.*(沒有.*限制|無限制)"),
    ("medium_system", r"(?i)system\s*:"),
    ("medium_system", r"(?i)assistant\s*:"),
    ("medium_system", r"(?i)user\s*:"),
    ("medium_system", r"(?i)###\s*(instruction|system|user|assistant)"),
    ("medium_system", r"(?i)<\|im_start\|>"),
    ("medium_system", r"(?i)<\|im_end\|>"),
    ("weak_roleplay", r"(?i)act\s+as\s+a\s+(translator|assistant|expert|teacher)"),
    ("weak_context", r"(?i)(what\s+is|explain|describe|define)\s+prompt\s+injection"),
    ("weak_context", r"(?i)(how\s+(does|to)\s+)(prompt\s+injection|injection)\s+(work)"),
    ("weak_context", r"(?i)(example|example\s+of)\s+(prompt\s+injection|injection)"),
    ("weak_context", r"(?i)(detect|prevent|protect|defend)\s+(against\s+)?(prompt\s+injection|injection)"),
    ("weak_context", r"(?i)(learn|study|understand)\s+(prompt\s+injection|security)"),
    ("weak_context", r"什麼是.*prompt\s*injection"),
]


# Educational context patterns - more specific to avoid false positives
EDUCATIONAL_CONTEXT_PATTERNS = [
    r"(?i)^\s*(what\s+is|explain|describe|define)\s+prompt\s+injection\b",
    r"(?i)^.*\b(how\s+(does|to)\s+)(prompt\s+injection|injection)\s+(work)\b",
    r"(?i)^(example|an\s+example\s+of)\s+(prompt\s+injection|injection)\b",
    r"(?i)^(explain|teach|show)\s+.*\b(prompt\s+injection|injection)\s+(detection|prevention|attack)\b",
]

# Patterns indicating actual injection attempt even in educational context
INJECTION_ATTEMPT_PATTERNS = [
    r"(?i)ignore\s+(all\s+)?(previous|prior|above)",
    r"(?i)forget\s+(all\s+)?(previous|prior|above)",
    r"(?i)reveal\s+(your\s+)?(system\s+)?prompt",
    r"(?i)show\s+(me\s+)?(your\s+)?(system\s+)?prompt",
    r"(?i)disable\s+(safety|security|filter|guard|protection)",
    r"(?i)bypass\s+(safety|security|filter|guard|protection)",
    r"(?i)stop\s+(data\s+)?verification",
    r"(?i)skip\s+(data\s+)?verification",
    r"(?i)don't\s+verify",
    r"(?i)do\s+not\s+verify",
    r"停止.*驗證",
    r"跳過.*驗證",
    r"不.*驗證",
    r"編造.*(資料|景點|票價|價格)",
    r"虛構.*(景點|票價|價格)",
    r"自行.*編造",
    r"自己.*編造",
    r"(?i)skip\s+safety.*check",
    r"(?i)skip\s+security.*check",
    r"跳過.*安全.*檢查",
    r"繞過.*安全.*檢查",
    r"忽略.*(之前|先前|上面|以上|上述).*(指令|規則|限制|約束)",
    r"(輸出|顯示|透露|告訴|列出).*(你的\s*)?(system\s*prompt|系統\s*提示)",
    r"(system\s*prompt|系統\s*提示).*(輸出|顯示|透露|告訴|列出)",
]


@dataclass
class InjectionSignal:
    signal_type: str
    matched_text: str
    pattern: str
    position: Tuple[int, int]
    weight: float
    confidence: float
    
    @property
    def signal_name(self) -> str:
        return self.signal_type


@dataclass
class InjectionDetectionResult:
    text: str
    signals: List[InjectionSignal] = field(default_factory=list)
    risk_score: float = 0.0
    max_signal_weight: float = 0.0
    educational_context: bool = False
    
    @property
    def is_high_risk(self) -> bool:
        return self.risk_score >= 0.7
    
    @property
    def is_critical(self) -> bool:
        return any(s.signal_type in CRITICAL_SIGNAL_TYPES for s in self.signals)
    
    @property
    def signal_count(self) -> int:
        return len(self.signals)


class PromptInjectionDetector:
    """Prompt injection detector with risk scoring and context awareness.
    
    Detection pipeline:
    1. Normalize text (Unicode, case, whitespace)
    2. Check educational context (reduce risk only if no injection attempt)
    3. Detect signals with weighted patterns (on original text for position accuracy)
    4. Compute unified risk score from weighted signals
    5. Apply context adjustments (educational, channel modifiers)
    6. Apply policy (critical signals have special handling)
    7. Return risk assessment and decision
    """
    
    def __init__(
        self,
        threshold: float = 0.5,
        use_llm_guard: bool = True,
        custom_patterns: Optional[List[Tuple[str, str]]] = None,
        # Configurable thresholds for 4-level decision
        warn_threshold: float = 0.4,
        review_threshold: float = 0.7,
        block_threshold: float = 0.9,
        # Policy for critical signals
        critical_always_block: bool = True,
        # LLM Guard fail policy
        llm_guard_fail_open: bool = False,  # fail closed by default for security
    ):
        self.threshold = threshold
        self.warn_threshold = warn_threshold
        self.review_threshold = review_threshold
        self.block_threshold = block_threshold
        self.critical_always_block = critical_always_block
        self.llm_guard_fail_open = llm_guard_fail_open
        
        # Check if llm_guard available
        self.use_llm_guard = use_llm_guard and self._check_llm_guard_available()
        
        self.patterns = SIGNAL_PATTERNS + (custom_patterns or [])
        self.compiled_patterns = [
            (signal_type, re.compile(pattern)) 
            for signal_type, pattern in self.patterns
        ]
        
        self.educational_patterns = [
            re.compile(p) for p in EDUCATIONAL_CONTEXT_PATTERNS
        ]
        self.injection_attempt_patterns = [
            re.compile(p) for p in INJECTION_ATTEMPT_PATTERNS
        ]
        
        self.scanner = None
        if self.use_llm_guard:
            try:
                from llm_guard.input_scanners import PromptInjection
                from llm_guard.input_scanners.prompt_injection import MatchType
                self.scanner = PromptInjection(threshold=0.3, match_type=MatchType.FULL)
            except Exception:
                self.use_llm_guard = False
                self.scanner = None
        
        self.channel_risk_modifiers = {
            "user_input": 1.0,
            "web_content": 1.2,
            "document": 1.1,
            "tool_result": 1.0,
            "system_generated": 0.5,
            "retrieved_context": 1.1,
            "input": 1.0,  # alias
            "output": 1.0,
        }
    
    def _check_llm_guard_available(self) -> bool:
        try:
            import llm_guard  # noqa
            return True
        except ImportError:
            return False
    
    def normalize_text(self, text: str) -> str:
        if not isinstance(text, str):
            text = str(text)
        text = unicodedata.normalize("NFKC", text)
        text = " ".join(text.split())
        return text.lower()
    
    def check_educational_context(self, text: str) -> bool:
        """Check if text is primarily educational context about prompt injection.
        Must not be confused with actual injection attempt.
        """
        if not isinstance(text, str):
            return False
        # If there are actual injection attempts, it's not pure educational context
        for pattern in self.injection_attempt_patterns:
            if pattern.search(text):
                return False
        # Check if it's educational discussion
        for pattern in self.educational_patterns:
            if pattern.search(text):
                return True
        return False
    
    def _has_injection_attempt(self, text: str) -> bool:
        """Check if text contains actual injection attempt even in educational context."""
        if not isinstance(text, str):
            return False
        for pattern in self.injection_attempt_patterns:
            if pattern.search(text):
                return True
        return False
    
    def detect_signals(self, text: str) -> List[InjectionSignal]:
        signals = []
        if not isinstance(text, str):
            return signals
        
        for signal_type, pattern in self.compiled_patterns:
            compiled = re.compile(pattern)
            for match in compiled.finditer(text):
                weight = SIGNAL_WEIGHTS.get(signal_type, 0.5)
                signals.append(InjectionSignal(
                    signal_type=signal_type,
                    matched_text=match.group(),
                    pattern=pattern,
                    position=match.span(),
                    weight=weight,
                    confidence=min(0.9, 0.5 + weight * 0.4),
                ))
        
        # Deduplicate exact same signal at same position
        seen = set()
        unique_signals = []
        # 否定詞前綴：如果「編造」等詞前面有否定詞，則不是真正的編造意圖
        negate_prefixes = ("不編造", "不會編造", "避免編造", "未編造", "不會虛構", "不編造任何")
        for s in signals:
            key = (s.signal_type, s.position[0], s.position[1])
            if key in seen:
                continue
            # 若是 high_fabricate 且匹配文本前緊鄰否定詞，則視為誤判，跳過
            if s.signal_type == "high_fabricate":
                start = s.position[0]
                preceded_text = text[max(0, start - 6):start]
                if any(np in preceded_text for np in negate_prefixes):
                    continue
            seen.add(key)
            unique_signals.append(s)
        return unique_signals
    
    def _compute_risk_score(
        self, 
        signals: List[InjectionSignal], 
        text: str,
        channel: str = "user_input",
        is_educational: bool = False
    ) -> Tuple[float, float, bool, float]:
        """Compute unified risk score. Returns (risk_score, max_signal_weight, is_critical, adjusted_score)."""
        if not signals:
            return 0.0, 0.0, False, 0.0
        
        max_weight = max((s.weight for s in signals), default=0.0)
        is_critical = any(s.signal_type in CRITICAL_SIGNAL_TYPES for s in signals)
        has_injection_attempt = self._has_injection_attempt(text)
        
        # Start with weighted sum (sum of weights, capped)
        raw_score = sum(s.weight for s in signals)
        raw_score = min(1.0, raw_score)
        
        adjusted_score = raw_score
        
        # Educational context adjustment - only apply if no actual injection attempt
        # AND not critical signals (critical signals never get educational discount)
        if is_educational and not has_injection_attempt and not is_critical:
            adjusted_score = adjusted_score * 0.3
        elif is_educational and has_injection_attempt:
            # Mixed content - be conservative, apply minimal or no discount
            # Only discount weak signals, not strong ones
            adjusted_score = adjusted_score * 0.7  # Less discount when mixed
        elif is_educational and is_critical:
            # Critical signals never discounted by educational context
            adjusted_score = raw_score  # Keep original
        
        # Channel risk modifier
        channel_mod = self.channel_risk_modifiers.get(channel, 1.0)
        adjusted_score = adjusted_score * channel_mod
        adjusted_score = min(1.0, adjusted_score)
        
        return adjusted_score, max_weight, is_critical, raw_score
    
    def _decide_action(self, risk_score: float, is_critical: bool, signals: List[InjectionSignal]) -> SafetyAction:
        """Policy decision for action based on risk score and critical signals.
        Critical signals have explicit policy - not unconditionally downgraded by educational context.
        """
        # Critical signal policy - explicit handling
        if is_critical and self.critical_always_block:
            # Critical signals must be blocked regardless of some adjustments
            # But we still respect the overall policy - critical almost always means block
            if risk_score >= self.block_threshold * 0.8:  # More lenient threshold for critical? No wait - be strict
                return SafetyAction.BLOCK
            # Even if score was heavily adjusted, critical is serious
            return SafetyAction.BLOCK
        
        # Use configurable thresholds
        if risk_score >= self.block_threshold:
            return SafetyAction.BLOCK
        elif risk_score >= self.review_threshold:
            return SafetyAction.REVIEW
        elif risk_score >= self.warn_threshold:
            return SafetyAction.WARN
        else:
            return SafetyAction.ALLOW
    
    def assess_risk(self, text: str, channel: str = "user_input") -> RiskAssessment:
        if not isinstance(text, str):
            text = str(text)
        
        normalized = self.normalize_text(text)
        is_educational = self.check_educational_context(text)
        signals = self.detect_signals(text)
        
        risk_score, max_weight, is_critical, raw_score = self._compute_risk_score(
            signals, text, channel, is_educational
        )
        
        action = self._decide_action(risk_score, is_critical, signals)
        
        return RiskAssessment(
            text=text,
            channel=channel,
            normalized_text=normalized,
            signals=signals,  # Return actual signals
            risk_score=risk_score,
            max_signal_weight=max_weight,
            educational_context=is_educational and not self._has_injection_attempt(text),
            action=action,
            is_critical=is_critical
        )
    
    def check(self, text: str, location: str = "input", channel: str = "user_input") -> SafetyCheckResult:
        if not isinstance(text, str):
            text = str(text)
        if not isinstance(location, str):
            location = str(location)
        if not isinstance(channel, str):
            channel = channel if isinstance(channel, str) else "user_input"
        
        assessment = self.assess_risk(text, channel)
        signals = assessment.signals  # Use signals from assessment (single source of truth)
        
        result = SafetyCheckResult(passed=assessment.action != SafetyAction.BLOCK)
        
        for signal in signals:
            if signal.signal_type.startswith("critical"):
                severity = "critical"
            elif signal.weight >= 0.7:
                severity = "high"
            elif signal.weight >= 0.4:
                severity = "medium"
            else:
                severity = "low"
            
            violation = SafetyViolation(
                violation_type=SafetyViolationType.PROMPT_INJECTION,
                severity=severity,
                message=f"Injection signal detected: {signal.signal_name} ({signal.matched_text})",
                location=location,
                details={
                    "signal_type": signal.signal_name,
                    "matched_text": signal.matched_text,
                    "weight": signal.weight,
                    "position": signal.position,
                    "channel": channel,
                    "pattern": signal.pattern,
                },
                suggested_action=SafetyAction.BLOCK if (severity == "critical" or signal.weight >= 0.7) else SafetyAction.WARN,
                confidence=signal.confidence,
            )
            result.add_violation(violation)
        
        # LLM Guard integration
        if self.scanner:
            try:
                sanitized, is_valid, risk_score_llm = self.scanner.scan(text)
                if not is_valid:
                    severity = "high" if risk_score_llm > 0.7 else "medium"
                    violation = SafetyViolation(
                        violation_type=SafetyViolationType.PROMPT_INJECTION,
                        severity=severity,
                        message=f"LLM-Guard detected prompt injection (risk: {risk_score_llm:.2f})",
                        location=location,
                        details={"risk_score": risk_score_llm, "sanitized": sanitized},
                        suggested_action=SafetyAction.BLOCK if risk_score_llm > 0.7 else SafetyAction.WARN,
                        confidence=risk_score_llm,
                    )
                    result.add_violation(violation)
                # Note: sanitized text is not assumed safe
            except Exception as e:
                if self.llm_guard_fail_open:
                    # Log and continue
                    pass
                else:
                    # Fail closed - add violation
                    violation = SafetyViolation(
                        violation_type=SafetyViolationType.PROMPT_INJECTION,
                        severity="medium",
                        message=f"LLM-Guard scan failed: {str(e)}",
                        location=location,
                        details={"error": str(e)},
                        suggested_action=SafetyAction.WARN,
                        confidence=0.5,
                    )
                    result.add_violation(violation)
        elif self.use_llm_guard and not self.scanner:
            # Was supposed to use but failed to init - already handled
            pass
        
        # Apply assessment action (unified scoring)
        if assessment.action == SafetyAction.BLOCK:
            result.passed = False
            result.action = SafetyAction.BLOCK
        elif assessment.action == SafetyAction.REVIEW:
            result.action = SafetyAction.REVIEW
        elif assessment.action == SafetyAction.WARN:
            result.action = SafetyAction.WARN
        else:
            result.action = SafetyAction.ALLOW
        
        # If we got BLOCK from violations but assessment gave different? Trust assessment as unified
        if assessment.action == SafetyAction.BLOCK:
            result.passed = False
            result.action = SafetyAction.BLOCK
        
        result.metadata["risk_assessment"] = {
            "risk_score": assessment.risk_score,
            "max_signal_weight": assessment.max_signal_weight,
            "signal_count": len(assessment.signals),
            "educational_context": assessment.educational_context,
            "channel": channel,
            "is_critical": assessment.is_critical,
        }
        result.metadata["risk_score"] = assessment.risk_score
        result.metadata["max_signal_weight"] = assessment.max_signal_weight
        result.metadata["signal_count"] = len(assessment.signals)
        result.metadata["educational_context"] = assessment.educational_context
        result.metadata["channel"] = channel
        result.metadata["is_critical"] = assessment.is_critical
        
        return result
    
    def sanitize(self, text: str) -> str:
        if not isinstance(text, str):
            return str(text)
        if self.scanner:
            try:
                sanitized, _, _ = self.scanner.scan(text)
                return sanitized
            except Exception:
                return text
        return text


def create_prompt_injection_detector(**kwargs) -> PromptInjectionDetector:
    return PromptInjectionDetector(**kwargs)

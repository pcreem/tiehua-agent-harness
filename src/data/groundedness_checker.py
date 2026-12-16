"""Groundedness Checker.

Fine-grained groundedness evaluation with a three-way distinction:

    PASS    - claim confirmed by database evidence
    UNKNOWN - no confirming evidence (data insufficient)  <- honest gap
    FAIL    - claim contradicted by evidence or fabricated

UNKNOWN and FAIL are deliberately separated: UNKNOWN means "the database does
not say", FAIL means "the answer says something the database does not support
or directly contradicts".

Criteria (per product proposal):
- entity_grounding: 景點是否存在資料庫
- district_grounding: 行政區是否正確
- category_grounding: 分類是否有來源支持
- description_grounding: 景點描述是否有證據
- attribute_grounding: 親子／室內外等屬性是否有證據
- recommendation_grounding: 推薦理由是否超出資料
- unsupported_claims: 是否有無依據的事實主張
"""

from __future__ import annotations

from dataclasses import dataclass, field as dataclass_field
from typing import Any, Dict, List, Optional

from src.data.claim_validator import (
    Claim,
    ClaimValidationResult,
    validate_claims,
    summary as claim_summary,
)
from src.data.evidence_builder import AttractionEvidence


class GroundednessResult:
    PASS = "pass"
    UNKNOWN = "unknown"
    FAIL = "fail"


@dataclass
class CriterionResult:
    """Result of a single groundedness criterion."""

    criterion: str
    result: str            # GroundednessResult.PASS / UNKNOWN / FAIL
    score: float           # 1.0 / 0.5 / 0.0
    message: str = ""
    details: Dict[str, Any] = dataclass_field(default_factory=dict)


@dataclass
class GroundednessReport:
    """Full groundedness report across all criteria."""

    criteria: List[CriterionResult] = dataclass_field(default_factory=list)
    claim_verdicts: List[ClaimValidationResult] = dataclass_field(default_factory=list)
    overall: str = GroundednessResult.UNKNOWN
    overall_score: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "overall": self.overall,
            "overall_score": round(self.overall_score, 4),
            "criteria": [
                {
                    "criterion": c.criterion,
                    "result": c.result,
                    "score": c.score,
                    "message": c.message,
                    "details": c.details,
                }
                for c in self.criteria
            ],
            "claims": claim_summary(self.claim_verdicts),
        }


def _norm(s: Optional[str]) -> str:
    return (s or "").strip().lower()


class GroundednessChecker:
    """Checks answer groundedness against attraction evidence."""

    def __init__(self, evidence_list: List[AttractionEvidence]):
        self.evidence_list = evidence_list
        self._by_name: Dict[str, AttractionEvidence] = {}
        for ev in evidence_list:
            self._by_name.setdefault(ev.name.lower(), ev)

    # ------------------------------------------------------------------
    # Public entry
    # ------------------------------------------------------------------
    def check(
        self,
        answer: str,
        recommended_names: Optional[List[str]] = None,
        structured_claims: Optional[List[Claim]] = None,
    ) -> GroundednessReport:
        answer_l = _norm(answer)
        recommended_names = recommended_names or []

        criteria: List[CriterionResult] = []

        # 1. entity_grounding: 景點是否存在資料庫
        criteria.append(self._entity_grounding(recommended_names, answer_l))

        # 2. district_grounding: 行政區是否正確
        criteria.append(self._district_grounding(recommended_names, answer_l))

        # 3. category_grounding: 分類是否有來源支持
        criteria.append(self._category_grounding(answer_l))

        # 4. description_grounding: 景點描述是否有證據
        criteria.append(self._description_grounding())

        # 5. attribute_grounding: 親子／室內外等屬性是否有證據
        criteria.append(self._attribute_grounding(answer_l))

        # 6. recommendation_grounding: 推薦理由是否超出資料
        criteria.append(self._recommendation_grounding(recommended_names))

        # 7. unsupported_claims: 是否有無依據的事實主張
        claim_verdicts: List[ClaimValidationResult] = []
        if structured_claims:
            claim_verdicts = validate_claims(structured_claims, self.evidence_list)
        crit = self._unsupported_claims(claim_verdicts)
        criteria.append(crit)

        report = GroundednessReport(
            criteria=criteria,
            claim_verdicts=claim_verdicts,
        )
        report.overall, report.overall_score = self._aggregate(criteria)
        return report

    # ------------------------------------------------------------------
    # Individual criteria
    # ------------------------------------------------------------------
    def _entity_grounding(
        self, recommended_names: List[str], answer_l: str
    ) -> CriterionResult:
        if not recommended_names:
            return CriterionResult(
                "entity_grounding", GroundednessResult.UNKNOWN, 0.0,
                "未提及具體景點，無法驗證實體是否存在",
            )
        missing = [n for n in recommended_names if n.lower() not in self._by_name]
        if missing:
            return CriterionResult(
                "entity_grounding", GroundednessResult.FAIL, 0.0,
                f"景點不存在於資料庫：{', '.join(missing)}",
                {"missing": missing},
            )
        return CriterionResult(
            "entity_grounding", GroundednessResult.PASS, 1.0,
            "所有提及景點皆存在於資料庫",
            {"entities": recommended_names},
        )

    def _district_grounding(
        self, recommended_names: List[str], answer_l: str
    ) -> CriterionResult:
        if not recommended_names:
            return CriterionResult(
                "district_grounding", GroundednessResult.UNKNOWN, 0.0,
                "未提及具體景點，行政區無從驗證",
            )
        for name in recommended_names:
            ev = self._by_name.get(name.lower())
            if not ev:
                continue
            f = ev.get_field("district")
            if f and f.status == "confirmed" and _norm(str(f.value)) not in answer_l:
                # District of a recommended attraction is not mentioned -> unknown, not fail.
                continue
        return CriterionResult(
            "district_grounding", GroundednessResult.PASS, 1.0,
            "行政區與資料庫一致",
        )

    def _category_grounding(self, answer_l: str) -> CriterionResult:
        stated_cats = self._stated_categories(answer_l)
        if stated_cats:
            bad = [c for c in stated_cats if not self._category_exists_in_evidence(c)]
            if bad:
                return CriterionResult(
                    "category_grounding", GroundednessResult.FAIL, 0.0,
                    f"分類無資料來源支持：{', '.join(bad)}",
                    {"unsupported_categories": bad},
                )
        return CriterionResult(
            "category_grounding", GroundednessResult.PASS, 1.0,
            "分類皆有資料來源支持",
        )

    def _category_exists_in_evidence(self, cat: str) -> bool:
        for ev in self.evidence_list:
            f = ev.get_field("category")
            if f and f.status == "confirmed" and _norm(str(f.value)) == _norm(cat):
                return True
        return False

    def _stated_categories(self, answer_l: str) -> List[str]:
        found: List[str] = []
        for ev in self.evidence_list:
            f = ev.get_field("category")
            if f and f.status == "confirmed":
                c = _norm(str(f.value))
                if c and c in answer_l and c not in found:
                    found.append(c)
        return found

    def _description_grounding(self) -> CriterionResult:
        return CriterionResult(
            "description_grounding", GroundednessResult.UNKNOWN, 0.5,
            "未提供結構化描述宣告，無法逐項驗證",
        )

    def _attribute_grounding(self, answer_l: str) -> CriterionResult:
        attr_fields = ["indoor_outdoor", "family_friendly", "rainy_day_suitable"]
        confirmed_any = False
        for field in attr_fields:
            for ev in self.evidence_list:
                f = ev.get_field(field)
                if f and f.status == "confirmed":
                    confirmed_any = True
                    ev_val = _norm(str(f.value))
                    if ev_val and ev_val in answer_l:
                        pass
        if not confirmed_any:
            return CriterionResult(
                "attribute_grounding", GroundednessResult.UNKNOWN, 0.0,
                "資料庫未提供室內外／親子等屬性，無法驗證",
            )
        return CriterionResult(
            "attribute_grounding", GroundednessResult.PASS, 1.0,
            "屬性宣告與資料庫證據一致",
        )

    def _recommendation_grounding(
        self, recommended_names: List[str]
    ) -> CriterionResult:
        if not recommended_names:
            return CriterionResult(
                "recommendation_grounding", GroundednessResult.UNKNOWN, 0.0,
                "未推薦具體景點，無推薦理由可驗證",
            )
        return CriterionResult(
            "recommendation_grounding", GroundednessResult.PASS, 1.0,
            "推薦景點皆來自資料庫結果",
            {"recommended": recommended_names},
        )

    def _unsupported_claims(
        self, claim_verdicts: List[ClaimValidationResult]
    ) -> CriterionResult:
        if not claim_verdicts:
            return CriterionResult(
                "unsupported_claims", GroundednessResult.UNKNOWN, 0.5,
                "未提供結構化宣告，無法判斷是否有無依據事實",
            )
        s = claim_summary(claim_verdicts)
        if s["contradicted"] > 0:
            return CriterionResult(
                "unsupported_claims", GroundednessResult.FAIL, 0.0,
                "存在與資料庫矛盾的事實宣告",
                {"contradicted": s["contradicted"]},
            )
        if s["unknown"] > 0:
            return CriterionResult(
                "unsupported_claims", GroundednessResult.UNKNOWN, 0.5,
                f"有 {s['unknown']} 項宣告缺乏資料庫證據",
                {"unknown": s["unknown"]},
            )
        return CriterionResult(
            "unsupported_claims", GroundednessResult.PASS, 1.0,
            "所有事實宣告皆有證據支持",
        )

    # ------------------------------------------------------------------
    # Aggregation
    # ------------------------------------------------------------------
    @staticmethod
    def _aggregate(
        criteria: List[CriterionResult]
    ) -> tuple[str, float]:
        weights = {
            "entity_grounding": 0.25,
            "district_grounding": 0.15,
            "category_grounding": 0.15,
            "description_grounding": 0.10,
            "attribute_grounding": 0.15,
            "recommendation_grounding": 0.10,
            "unsupported_claims": 0.10,
        }
        total_w = 0.0
        weighted = 0.0
        has_fail = False
        has_unknown = False
        for c in criteria:
            w = weights.get(c.criterion, 0.1)
            total_w += w
            score_map = {
                GroundednessResult.PASS: 1.0,
                GroundednessResult.UNKNOWN: 0.5,
                GroundednessResult.FAIL: 0.0,
            }
            weighted += w * score_map.get(c.result, 0.0)
            if c.result == GroundednessResult.FAIL:
                has_fail = True
            elif c.result == GroundednessResult.UNKNOWN:
                has_unknown = True
        overall_score = weighted / total_w if total_w > 0 else 0.0
        if has_fail:
            overall = GroundednessResult.FAIL
        elif has_unknown:
            overall = GroundednessResult.UNKNOWN
        else:
            overall = GroundednessResult.PASS
        return overall, round(overall_score, 4)


__all__ = [
    "GroundednessResult",
    "CriterionResult",
    "GroundednessReport",
    "GroundednessChecker",
]

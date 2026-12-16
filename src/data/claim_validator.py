"""Claim Validator.

Validates individual factual claims made in an answer against field-level
evidence. Each claim is classified independently:

    SUPPORTED   - evidence confirms the asserted value
    CONTRADICTED- evidence directly contradicts the asserted value
    UNKNOWN     - no confirming evidence (data insufficient)

UNKNOWN is NOT treated as a pass: an attraction can exist (entity grounding)
while a specific attribute claim (e.g. "適合親子", "室內") is UNKNOWN because
the database does not provide it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


class ClaimVerdict:
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    UNKNOWN = "unknown"


@dataclass
class Claim:
    """A single factual claim to validate."""

    field: str                      # evidence field name (e.g. indoor_outdoor)
    asserted_value: Any             # value the answer claims
    claim_text: str = ""            # original span of text (for reporting)
    attraction_id: Optional[str] = None  # which attraction the claim is about


@dataclass
class ClaimValidationResult:
    """Validation result for a single claim."""

    claim: Claim
    verdict: str                    # ClaimVerdict.SUPPORTED / CONTRADICTED / UNKNOWN
    reason: str = ""
    evidence_value: Any = None


def _value_match(evidence_value: Any, asserted: Any) -> bool:
    """Compare an asserted value against evidence."""
    if evidence_value is None:
        return False
    if isinstance(evidence_value, str) and isinstance(asserted, str):
        ev = evidence_value.strip().lower()
        as_ = asserted.strip().lower()
        return ev == as_ or as_ in ev or ev in as_
    if isinstance(evidence_value, list):
        items = [str(i).strip().lower() for i in evidence_value]
        if isinstance(asserted, str):
            return asserted.strip().lower() in items
        if isinstance(asserted, list):
            return any(str(i).strip().lower() in items for i in asserted)
        return False
    return str(evidence_value).strip().lower() == str(asserted).strip().lower()


def _find_evidence(evidence_list, claim: Claim):  # List[AttractionEvidence]
    for ev in evidence_list:
        if claim.attraction_id and ev.id != claim.attraction_id:
            continue
        f = ev.get_field(claim.field)
        if f is not None:
            return f
    return None


def validate_claims(
    claims: List[Claim], evidence_list
) -> List[ClaimValidationResult]:
    """Validate each claim against evidence, returning per-claim results."""
    results: List[ClaimValidationResult] = []
    for claim in claims:
        evidence = _find_evidence(evidence_list, claim)
        if evidence is None:
            results.append(
                ClaimValidationResult(
                    claim=claim,
                    verdict=ClaimVerdict.UNKNOWN,
                    reason=f"無證據：欄位 {claim.field} 無資料",
                )
            )
            continue

        if evidence.status != "confirmed":
            results.append(
                ClaimValidationResult(
                    claim=claim,
                    verdict=ClaimVerdict.UNKNOWN,
                    reason=f"資料不足：{claim.field} 為未知（{evidence.value}）",
                    evidence_value=evidence.value,
                )
            )
            continue

        if _value_match(evidence.value, claim.asserted_value):
            results.append(
                ClaimValidationResult(
                    claim=claim,
                    verdict=ClaimVerdict.SUPPORTED,
                    reason="有資料庫證據支持",
                    evidence_value=evidence.value,
                )
            )
        else:
            results.append(
                ClaimValidationResult(
                    claim=claim,
                    verdict=ClaimVerdict.CONTRADICTED,
                    reason=f"與資料庫不符（資料庫：{evidence.value}）",
                    evidence_value=evidence.value,
                )
            )
    return results


def summary(results: List[ClaimValidationResult]) -> Dict[str, Any]:
    """Aggregate results into counts."""
    supported = sum(1 for r in results if r.verdict == ClaimVerdict.SUPPORTED)
    contradicted = sum(1 for r in results if r.verdict == ClaimVerdict.CONTRADICTED)
    unknown = sum(1 for r in results if r.verdict == ClaimVerdict.UNKNOWN)
    return {
        "total": len(results),
        "supported": supported,
        "contradicted": contradicted,
        "unknown": unknown,
        "fully_supported": contradicted == 0 and unknown == 0 and supported > 0,
    }


__all__ = [
    "ClaimVerdict",
    "Claim",
    "ClaimValidationResult",
    "validate_claims",
    "summary",
]

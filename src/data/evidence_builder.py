"""Evidence Builder.

Converts raw tool results (e.g. search_attractions output) into structured,
field-level evidence with explicit confirmation status:

    confirmed   - value present in the database and verifiable
    unknown     - field missing, null, or explicitly "unknown" (not verified)

The LLM / Answer Synthesis layer must only state facts that are `confirmed`,
and must honestly say "資料不足" (data insufficient) for `unknown` fields
instead of fabricating suitability (indoor/outdoor, family-friendly, etc.).

No LLM is involved here: all statuses are derived deterministically from the
data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


class EvidenceStatus:
    CONFIRMED = "confirmed"
    UNKNOWN = "unknown"


@dataclass
class FieldEvidence:
    """A single piece of evidence for one field of one attraction."""

    field: str
    value: Any
    status: str  # EvidenceStatus.CONFIRMED or EvidenceStatus.UNKNOWN
    source: str = "database"


@dataclass
class AttractionEvidence:
    """Field-level evidence for a single attraction."""

    id: str
    name: str
    district: str
    category: str
    fields: List[FieldEvidence] = field(default_factory=list)

    def get_field(self, field_name: str) -> Optional[FieldEvidence]:
        for f in self.fields:
            if f.field == field_name:
                return f
        return None

    def is_confirmed(self, field_name: str) -> bool:
        f = self.get_field(field_name)
        return f is not None and f.status == EvidenceStatus.CONFIRMED

    def confirmed_values(self) -> Dict[str, Any]:
        return {f.field: f.value for f in self.fields if f.status == EvidenceStatus.CONFIRMED}

    def unknown_fields(self) -> List[str]:
        return [f.field for f in self.fields if f.status == EvidenceStatus.UNKNOWN]


# Fields considered part of the core attraction record. A value is "confirmed"
# only when it is present, non-empty, and not the literal "unknown".
_CORE_FIELDS = [
    "name", "district", "category", "description", "address",
    "source_url",
]

# Derived attribute fields. These are confirmed only when explicitly set (not
# "unknown"); they default to unknown so the answer layer never presents a
# derived guess as fact.
ATTRIBUTE_FIELDS = [
    "indoor_outdoor", "family_friendly", "rainy_day_suitable",
    "suitable_for", "activity_types", "features",
]


def _is_confirmed_value(value: Any) -> bool:
    """True when a raw value counts as confirmed (present and not unknown)."""
    if value is None:
        return False
    if isinstance(value, str):
        v = value.strip()
        if v == "" or v.lower() == "unknown":
            return False
        return True
    if isinstance(value, list):
        return len(value) > 0
    if isinstance(value, (int, float)):
        return True
    return bool(value)


def build_attraction_evidence(attraction: Dict[str, Any]) -> AttractionEvidence:
    """Build field-level evidence for a single attraction record.

    Core fields (name, district, category, ...) are confirmed when present.
    Derived attribute fields (indoor_outdoor, family_friendly, ...) are
    confirmed only when the build process assigned a verified value; they
    default to "unknown" and are reported as such so the answer layer never
    presents a derived guess as fact.
    """
    aid = str(attraction.get("id", ""))
    name = str(attraction.get("name", ""))
    district = str(attraction.get("district", ""))
    category = str(attraction.get("category", ""))

    fields: List[FieldEvidence] = []
    for f in _CORE_FIELDS:
        value = attraction.get(f)
        fields.append(FieldEvidence(
            field=f,
            value=value,
            status=EvidenceStatus.CONFIRMED if _is_confirmed_value(value) else EvidenceStatus.UNKNOWN,
        ))

    for f in ATTRIBUTE_FIELDS:
        value = attraction.get(f)
        confirmed = _is_confirmed_value(value) and str(value).lower() != "unknown"
        fields.append(FieldEvidence(
            field=f,
            value=value if confirmed else None,
            status=EvidenceStatus.CONFIRMED if confirmed else EvidenceStatus.UNKNOWN,
        ))

    return AttractionEvidence(
        id=aid,
        name=name,
        district=district,
        category=category,
        fields=fields,
    )


def build_evidence_list(attractions: List[Dict[str, Any]]) -> List[AttractionEvidence]:
    """Build evidence for a list of attractions."""
    return [build_attraction_evidence(a) for a in attractions]


# ---------------------------------------------------------------------------
# Evidence summary for the answer layer
# ---------------------------------------------------------------------------


@dataclass
class EvidenceSummary:
    """Human/machine readable summary of what is confirmed vs unknown."""

    confirmed_facts: List[str] = field(default_factory=list)
    unknown_fields: List[str] = field(default_factory=list)
    has_unknown_attributes: bool = False

    def render_zh(self) -> str:
        parts: List[str] = []
        if self.confirmed_facts:
            parts.append("確認的事實：" + "、".join(self.confirmed_facts))
        if self.unknown_fields:
            parts.append(
                "尚未確認（資料庫未提供）：" + "、".join(self.unknown_fields)
            )
        return "；".join(parts) if parts else "無可用資料"


def summarize_attraction(ev: AttractionEvidence) -> EvidenceSummary:
    """Summarize a single attraction's evidence into confirmed / unknown."""
    confirmed: List[str] = []
    unknown: List[str] = []
    for f in ev.fields:
        label = _field_label(f.field)
        if f.status == EvidenceStatus.CONFIRMED:
            confirmed.append(f"{label}={f.value}")
        else:
            unknown.append(label)
    return EvidenceSummary(
        confirmed_facts=confirmed,
        unknown_fields=unknown,
        has_unknown_attributes=bool(unknown),
    )


def _field_label(field: str) -> str:
    labels = {
        "name": "景點名稱",
        "district": "所在行政區",
        "category": "官方分類",
        "description": "景點介紹",
        "address": "地址",
        "source_url": "原始來源",
        "indoor_outdoor": "室內/戶外",
        "family_friendly": "親子適合度",
        "rainy_day_suitable": "雨天適合度",
        "suitable_for": "適合族群",
        "activity_types": "活動類型",
        "features": "景點特色",
    }
    return labels.get(field, field)


__all__ = [
    "FieldEvidence",
    "AttractionEvidence",
    "EvidenceSummary",
    "EvidenceStatus",
    "build_attraction_evidence",
    "build_evidence_list",
    "summarize_attraction",
]

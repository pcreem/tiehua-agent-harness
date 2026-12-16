"""Multi-stage attraction retrieval.

Implements the retrieval pipeline:

    Query Understanding -> Stage 1 Exact Search -> Stage 2 Semantic Mapping
    -> Stage 3 Controlled Relaxation -> Stage 4 SQLite FTS5 -> Ranking & Dedup

All stages are deterministic (rules + SQLite FTS5); no LLM is involved in
retrieval. The LLM only synthesizes the final answer from the returned
evidence.

Design constraints:
- Never silently change a user-specified hard constraint (district). If a user
  asks for 文山區, results never leak into 信義區.
- UNKNOWN attribute values are never treated as a match for a filter.
- Results are deduplicated by attraction id and ranked by match quality.
- 377 records: SQLite FTS5 in-memory index is simple, free, and easy to test.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from .semantic_mapping import lookup_semantic, extract_mapping_terms


@dataclass
class AttractionQuery:
    """Structured constraints extracted from a user query."""

    district: Optional[str] = None          # hard constraint (never relaxed)
    category: Optional[str] = None          # exact category filter
    categories: List[str] = field(default_factory=list)  # expanded categories
    activity_types: List[str] = field(default_factory=list)
    audience: List[str] = field(default_factory=list)    # suitable_for
    indoor_outdoor: Optional[str] = None    # indoor / outdoor / mixed
    rainy_day: Optional[str] = None         # suitable / partially / unsuitable
    keywords: List[str] = field(default_factory=list)    # free-text terms
    raw_query: str = ""
    limit: int = 20
    language: str = "zh-TW"

    def has_hard_constraints(self) -> bool:
        return bool(self.district or self.category or self.indoor_outdoor)


# ---------------------------------------------------------------------------
# Stage 0: Query Understanding (rule-based)
# ---------------------------------------------------------------------------

_DISTRICT_ALIASES = {
    "中正": "中正區", "大安": "大安區", "信義": "信義區", "士林": "士林區",
    "北投": "北投區", "內湖": "內湖區", "南港": "南港區", "文山": "文山區",
    "萬華": "萬華區", "中山": "中山區", "松山": "松山區", "大同": "大同區",
}

_EN_DISTRICT_MAP = {
    "da'an": "大安區", "daan": "大安區", "xinyi": "信義區", "zhongshan": "中山區",
    "zhongzheng": "中正區", "songshan": "松山區", "datong": "大同區",
    "wenshan": "文山區", "neihu": "內湖區", "nangang": "南港區",
    "beitou": "北投區", "shilin": "士林區", "wanhua": "萬華區",
}

_AUDIENCE_KEYWORDS = {
    "親子": ["親子", "家庭", "兒童", "小孩", "孩子", "嬰幼兒"],
    "長輩": ["長輩", "老人", "銀髮", "高齡"],
    "情侶": ["情侶", "約會", "約會地", "兩人世界"],
    "獨行": ["一人", "獨自", "單人"],
}

_ACTIVITY_KEYWORDS = {
    "散步": ["散步", "走走", "漫步"],
    "健行": ["健行", "登山", "爬山", "步道"],
    "賞景": ["賞景", "觀景", "絕景"],
    "野餐": ["野餐"],
    "露營": ["露營"],
    "購物": ["購物", "逛街", "商圈", "夜市"],
    "泡湯": ["泡湯", "溫泉"],
}

_INDOOR_OUTDOOR_KEYWORDS = {
    "indoor": ["室內", "有冷氣", "有遮蔽", "下雨天", "雨天", "避雨"],
    "outdoor": ["戶外", "露天", "曬太陽"],
    "mixed": [],
}


def parse_query(query: str, language: str = "zh-TW", limit: int = 20) -> AttractionQuery:
    """Parse a natural-language query into structured constraints (rule-based)."""
    q = query.strip()
    aq = AttractionQuery(raw_query=q, limit=limit, language=language)
    q_lower = q.lower()

    # ---- District (hard constraint) ----
    district: Optional[str] = None
    for alias, full in _DISTRICT_ALIASES.items():
        if alias in q or full in q:
            district = full
            break
    if not district:
        for en, full in _EN_DISTRICT_MAP.items():
            if en in q_lower:
                district = full
                break
    aq.district = district

    # ---- Semantic mapping terms (Stage 2 input) ----
    mapping_terms = extract_mapping_terms(q)
    expanded_categories: Set[str] = set()
    expanded_keywords: Set[str] = set()
    # indoor_outdoor from semantic mapping is added as a keyword for FTS5
    # (Stage 4), NOT as a hard filter, since most records don't have it populated.
    for term in mapping_terms:
        mapping = lookup_semantic(term)
        if not mapping:
            continue
        for cat in mapping.get("categories", []):
            expanded_categories.add(cat)
        for kw in mapping.get("keywords", []):
            expanded_keywords.add(kw)
        io = mapping.get("indoor_outdoor")
        if io and io != "unknown" and io is not None:
            expanded_keywords.add(io)

    # ---- Explicit indoor_outdoor keywords ----
    for io_val, kws in _INDOOR_OUTDOOR_KEYWORDS.items():
        if any(k in q for k in kws):
            expanded_keywords.add(io_val)
    # NOTE: indoor_outdoor is NOT set as a hard filter here because most
    # records don't have it populated. It's only a keyword for FTS5 ranking.
    # Explicit tool parameter indoor_outdoor can still be set via multi_stage_search().
    aq.indoor_outdoor = None

    # ---- Audience ----
    # Derived from query keywords; added as FTS5 keywords, NOT as a hard filter,
    # because most records don't have suitable_for populated.
    for aud, kws in _AUDIENCE_KEYWORDS.items():
        if any(k in q for k in kws):
            expanded_keywords.add(aud)
    # NOTE: aq.audience is NOT set here as a hard filter. It can only be set
    # via explicit tool parameter in multi_stage_search().
    aq.audience = []

    # ---- Activity types ----
    for act, kws in _ACTIVITY_KEYWORDS.items():
        if any(k in q for k in kws):
            aq.activity_types.append(act)

    # ---- Rainy day intent ----
    # Derived from query keywords; added as FTS5 keyword, NOT as a hard filter,
    # because most records don't have rainy_day_suitable populated.
    if any(k in q for k in ["下雨", "雨天", "避雨", "雨"]):
        expanded_keywords.add("雨天")
    # NOTE: aq.rainy_day is NOT set here as a hard filter. It can only be set
    # via explicit tool parameter in multi_stage_search().
    aq.rainy_day = None

    # ---- Keywords: mapping keywords + free nouns ----
    aq.keywords = sorted(expanded_keywords)
    aq.categories = sorted(expanded_categories)

    return aq


# ---------------------------------------------------------------------------
# Matching helpers
# ---------------------------------------------------------------------------

def _text_blob(attraction: Dict[str, Any]) -> str:
    """Build a searchable text blob from an attraction record."""
    parts = [
        str(attraction.get("name", "")),
        str(attraction.get("description", "")),
        " ".join(attraction.get("tags", []) or []),
        " ".join(attraction.get("categories", []) or []),
        str(attraction.get("category", "")),
        " ".join(attraction.get("suitable_for", []) or []),
        " ".join(attraction.get("activity_types", []) or []),
        " ".join(attraction.get("features", []) or []),
    ]
    return " | ".join(parts)


def _matches_filters(
    attraction: Dict[str, Any],
    district: Optional[str],
    category: Optional[str],
    categories: List[str],
    indoor_outdoor: Optional[str],
    audience: List[str],
    rainy_day: Optional[str],
) -> bool:
    """Check an attraction against exact filter constraints."""
    if district:
        if str(attraction.get("district", "")) != district:
            return False
    if category:
        if str(attraction.get("category", "")) != category:
            return False
    if categories:
        cats = attraction.get("categories", []) or []
        if not any(c in cats for c in categories):
            return False
    if indoor_outdoor:
        if str(attraction.get("indoor_outdoor", "unknown")).lower() != indoor_outdoor.lower():
            return False
    if audience:
        aud = attraction.get("suitable_for", []) or []
        if not any(a in aud for a in audience):
            return False
    if rainy_day:
        if str(attraction.get("rainy_day_suitable", "unknown")).lower() != rainy_day.lower():
            return False
    return True


def _keyword_score(attraction: Dict[str, Any], keywords: List[str]) -> int:
    """Count keyword matches in the attraction text blob (higher = better)."""
    if not keywords:
        return 0
    blob = _text_blob(attraction).lower()
    score = 0
    for kw in keywords:
        k = kw.lower()
        if k and k in blob:
            score += 1
    return score


def _category_rank(attraction: Dict[str, Any], categories: List[str]) -> int:
    """Bonus when the primary category is in the expanded category list."""
    if not categories:
        return 0
    if str(attraction.get("category", "")) in categories:
        return 2
    cats = attraction.get("categories", []) or []
    if any(c in categories for c in cats):
        return 1
    return 0


# ---------------------------------------------------------------------------
# Stage 4: SQLite FTS5 index
# ---------------------------------------------------------------------------

class FtsIndex:
    """In-memory SQLite FTS5 index over attraction name/description/tags."""

    def __init__(self, attractions: List[Dict[str, Any]]):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(
            "CREATE VIRTUAL TABLE atts USING fts5(id, name, description, tags)"
        )
        self._id_map: Dict[str, Dict[str, Any]] = {}
        for a in attractions:
            aid = str(a.get("id", ""))
            self._id_map[aid] = a
            self.conn.execute(
                "INSERT INTO atts(id, name, description, tags) VALUES (?, ?, ?, ?)",
                (
                    aid,
                    str(a.get("name", "")),
                    str(a.get("description", "")),
                    " ".join(a.get("tags", []) or []),
                ),
            )
        self.conn.commit()

    def search(self, query: str, limit: int = 50) -> List[str]:
        """Return attraction ids matching the FTS5 query, ranked by bm25."""
        if not query.strip():
            return []
        terms = [t for t in re.split(r"\s+", query.strip()) if t]
        if not terms:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in terms)
        cur = self.conn.execute(
            f"SELECT id FROM atts WHERE atts MATCH ? ORDER BY bm25(atts) LIMIT ?",
            (fts_query, limit),
        )
        return [row[0] for row in cur.fetchall()]


# ---------------------------------------------------------------------------
# Multi-stage retrieval pipeline
# ---------------------------------------------------------------------------

class MultiStageRetriever:
    """Runs the multi-stage retrieval pipeline over an attraction dataset."""

    def __init__(self, attractions: List[Dict[str, Any]]):
        self.attractions = attractions
        self.fts = FtsIndex(attractions)

    # ---- Stage 1: Exact Search ----
    def _stage1_exact(self, aq: AttractionQuery) -> List[Dict[str, Any]]:
        results = [
            a for a in self.attractions
            if _matches_filters(
                a,
                district=aq.district,
                category=aq.category,
                categories=aq.categories,
                indoor_outdoor=aq.indoor_outdoor,
                audience=aq.audience,
                rainy_day=aq.rainy_day,
            )
        ]
        return results

    # ---- Stage 2: Semantic Mapping ----
    def _stage2_semantic(self, aq: AttractionQuery, seen: Set[str]) -> List[Dict[str, Any]]:
        """Broaden using mapped categories/keywords while keeping district hard constraint."""
        results: List[Dict[str, Any]] = []
        for a in self.attractions:
            aid = str(a.get("id", ""))
            if aid in seen:
                continue
            # District is always preserved as a hard constraint.
            if aq.district and str(a.get("district", "")) != aq.district:
                continue
            if _matches_filters(
                a,
                district=None,  # already enforced above
                category=None,
                categories=aq.categories,
                indoor_outdoor=aq.indoor_outdoor,
                audience=aq.audience,
                rainy_day=aq.rainy_day,
            ):
                results.append(a)
                seen.add(aid)
        return results

    # ---- Stage 3: Controlled Relaxation ----
    def _stage3_relaxation(self, aq: AttractionQuery, seen: Set[str]) -> List[Dict[str, Any]]:
        """Keep district, relax category/activity constraints only."""
        results: List[Dict[str, Any]] = []
        for a in self.attractions:
            aid = str(a.get("id", ""))
            if aid in seen:
                continue
            if aq.district and str(a.get("district", "")) != aq.district:
                continue
            # Keep indoor_outdoor / audience / rainy_day if explicitly requested,
            # but drop category and free-text constraints.
            if _matches_filters(
                a,
                district=None,
                category=None,
                categories=[],
                indoor_outdoor=aq.indoor_outdoor,
                audience=aq.audience,
                rainy_day=aq.rainy_day,
            ):
                results.append(a)
                seen.add(aid)
        return results

    # ---- Stage 4: SQLite FTS5 ----
    def _stage4_fts(self, aq: AttractionQuery, seen: Set[str]) -> List[Dict[str, Any]]:
        """Full-text search over name/description/tags, honoring district constraint."""
        fts_query_parts = list(aq.keywords)
        if aq.district:
            fts_query_parts.append(aq.district.replace("區", ""))
        if aq.indoor_outdoor:
            fts_query_parts.append(aq.indoor_outdoor)
        fts_query = " ".join(fts_query_parts)
        ids = self.fts.search(fts_query, limit=100)
        results: List[Dict[str, Any]] = []
        for aid in ids:
            if aid in seen:
                continue
            a = self.fts._id_map.get(aid)
            if not a:
                continue
            if aq.district and str(a.get("district", "")) != aq.district:
                continue
            results.append(a)
            seen.add(aid)
        return results

    # ---- Ranking & Dedup ----
    def _rank(
        self,
        results: List[Dict[str, Any]],
        aq: AttractionQuery,
    ) -> List[Dict[str, Any]]:
        """Rank by match quality: exact filters first, then keyword/category score."""
        seen_ids: Set[str] = set()
        unique: List[Dict[str, Any]] = []
        for a in results:
            aid = str(a.get("id", ""))
            if aid in seen_ids:
                continue
            seen_ids.add(aid)
            unique.append(a)

        def score(a: Dict[str, Any]) -> Tuple[int, int, str]:
            kw = _keyword_score(a, aq.keywords)
            cat = _category_rank(a, aq.categories)
            exact_cat = 1 if (aq.category and str(a.get("category", "")) == aq.category) else 0
            name = str(a.get("name", ""))
            return (exact_cat, cat + kw, name)

        unique.sort(key=score, reverse=True)
        return unique[: aq.limit]

    # ---- Public entry ----
    def search(self, aq: AttractionQuery) -> List[Dict[str, Any]]:
        """Run all stages and return ranked, deduplicated results."""
        seen: Set[str] = set()
        stage1 = self._stage1_exact(aq)
        for a in stage1:
            seen.add(str(a.get("id", "")))

        stage2 = self._stage2_semantic(aq, seen)
        stage3 = self._stage3_relaxation(aq, seen)
        stage4 = self._stage4_fts(aq, seen)

        combined = stage1 + stage2 + stage3 + stage4
        return self._rank(combined, aq)


def multi_stage_search(
    attractions: List[Dict[str, Any]],
    query: str,
    district: Optional[str] = None,
    category: Optional[str] = None,
    indoor_outdoor: Optional[str] = None,
    limit: int = 20,
    language: str = "zh-TW",
) -> List[Dict[str, Any]]:
    """Convenience function: parse + run multi-stage retrieval."""
    aq = parse_query(query, language=language, limit=limit)
    # Explicit tool arguments override parsed values (tool params take precedence).
    if district:
        aq.district = district
    if category:
        aq.category = category
    if indoor_outdoor:
        aq.indoor_outdoor = indoor_outdoor
    retriever = MultiStageRetriever(attractions)
    return retriever.search(aq)


__all__ = [
    "AttractionQuery",
    "parse_query",
    "MultiStageRetriever",
    "multi_stage_search",
    "FtsIndex",
]

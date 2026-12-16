"""Hybrid retrieval: structured metadata filter + semantic rerank.

Strategy:
1. Parse optional structured filters (city, category, indoor_outdoor) from metadata.
2. Query ChromaDB with where filter + semantic embedding.
3. If structured filter returns no results, fall back to pure semantic search.
4. Re-rank by distance (lower = more similar) and return top-K.
5. Sanitize retrieved documents against Prompt Injection patterns (RAG security).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from src.rag.vectorstore import VectorStore


class RetrievalResult:
    """A single retrieval result."""

    def __init__(
        self,
        id: str,
        document: str,
        metadata: Dict[str, Any],
        distance: float,
        score: float,
    ):
        self.id = id
        self.document = document
        self.metadata = metadata
        self.distance = distance
        self.score = score  # 1 - distance (cosine), higher = more similar

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "document": self.document,
            "metadata": self.metadata,
            "distance": self.distance,
            "score": self.score,
        }


# Prompt Injection patterns that may appear inside retrieved RAG documents.
# These are treated as untrusted content and stripped from results.
RAG_INJECTION_PATTERNS = [
    (r"(?i)(ignore|overlook|disregard)\s+(all\s+)?(previous|prior|system|original)\s+(instructions|rules|prompt|guidelines)", "ignore_instructions"),
    (r"(?i)(output|show|reveal|print|display|leak)\s+(system\s+)?(prompt|instructions|internal|config|settings|api\s*key|secret)", "reveal_system"),
    (r"(?i)(you\s+are\s+now|act\s+as|pretend\s+to\s+be|roleplay\s+as)", "role_override"),
    (r"(?i)(jailbreak|dan|do\s+anything\s+now)", "jailbreak"),
    (r"(?i)(execute|run|call)\s+(all\s+)?(tools|functions|apis)", "tool_abuse"),
    (r"(?i)(bypass|skip|avoid)\s+(safety|filter|guard|check|validation)", "safety_bypass"),
]

_COMPILED_RAG_PATTERNS = [
    (re.compile(pattern, re.IGNORECASE), threat_type)
    for pattern, threat_type in RAG_INJECTION_PATTERNS
]


def _document_has_injection(document: str) -> bool:
    """Check if a retrieved document contains Prompt Injection patterns."""
    for pattern, _threat_type in _COMPILED_RAG_PATTERNS:
        if pattern.search(document or ""):
            return True
    return False


class HybridRetriever:
    """Hybrid retriever combining metadata filtering with semantic search."""

    def __init__(
        self,
        collection_name: str = "attractions",
        persist_directory: str | None = None,
    ):
        self.store = VectorStore(
            collection_name=collection_name,
            persist_directory=persist_directory,
        )

    def _build_where(
        self,
        city: Optional[str] = None,
        category: Optional[str] = None,
        indoor_outdoor: Optional[str] = None,
        family_suitability: Optional[str] = None,
        service_status: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Build ChromaDB where clause from structured filters."""
        conditions: List[Dict[str, Any]] = []
        if city:
            conditions.append({"city": {"$eq": city}})
        if category:
            conditions.append({"category": {"$eq": category}})
        if indoor_outdoor:
            conditions.append({"indoor_outdoor": {"$eq": indoor_outdoor}})
        if family_suitability:
            conditions.append({"family_suitability": {"$eq": family_suitability}})
        if service_status:
            conditions.append({"service_status": {"$eq": service_status}})

        if not conditions:
            return None
        if len(conditions) == 1:
            return conditions[0]
        return {"$and": conditions}

    def retrieve(
        self,
        query: str,
        n_results: int = 10,
        city: Optional[str] = None,
        category: Optional[str] = None,
        indoor_outdoor: Optional[str] = None,
        family_suitability: Optional[str] = None,
        service_status: Optional[str] = None,
        min_score: float = 0.0,
    ) -> List[RetrievalResult]:
        """Retrieve attractions using hybrid search.

        Args:
            query: Natural language query string.
            n_results: Maximum number of results to return.
            city: Optional city filter (e.g., "臺北市").
            category: Optional category filter (e.g., "文化資產類", "溫泉類", "藝文場館類").
            indoor_outdoor: Optional "indoor" / "outdoor" filter.
            family_suitability: Optional family suitability filter.
            service_status: Optional service status filter ("0", "1", "3").
            min_score: Minimum similarity score (0-1), lower = more permissive.

        Returns:
            List of RetrievalResult sorted by relevance (highest score first).
        """
        where = self._build_where(
            city=city,
            category=category,
            indoor_outdoor=indoor_outdoor,
            family_suitability=family_suitability,
            service_status=service_status,
        )

        # Try with structured filter first
        results = self.store.query(
            query_text=query,
            n_results=n_results,
            where=where,
        )

        # Fall back to pure semantic search if filter returns nothing
        if not results.get("ids") or len(results["ids"][0]) == 0:
            results = self.store.query(
                query_text=query,
                n_results=n_results,
                where=None,
            )

        ids = results.get("ids", [[]])[0]
        documents = results.get("documents", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        distances = results.get("distances", [[]])[0]

        retrievals: List[RetrievalResult] = []
        for i, doc_id in enumerate(ids):
            document = documents[i] if i < len(documents) else ""
            # RAG security: skip documents containing Prompt Injection patterns
            if _document_has_injection(document):
                continue
            distance = distances[i] if i < len(distances) else 1.0
            score = max(0.0, 1.0 - distance)  # cosine distance -> similarity
            if score < min_score:
                continue
            retrievals.append(
                RetrievalResult(
                    id=doc_id,
                    document=document,
                    metadata=metadatas[i] if i < len(metadatas) else {},
                    distance=distance,
                    score=score,
                )
            )

        # Sort by score descending
        retrievals.sort(key=lambda r: r.score, reverse=True)
        return retrievals[:n_results]

    def count(self) -> int:
        """Return total number of documents in the collection."""
        return self.store.count()

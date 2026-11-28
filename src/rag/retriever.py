"""Hybrid retrieval: structured metadata filter + semantic rerank.

Strategy:
1. Parse optional structured filters (city, category, indoor_outdoor) from metadata.
2. Query ChromaDB with where filter + semantic embedding.
3. If structured filter returns no results, fall back to pure semantic search.
4. Re-rank by distance (lower = more similar) and return top-K.
"""

from __future__ import annotations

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
        min_score: float = 0.0,
    ) -> List[RetrievalResult]:
        """Retrieve attractions using hybrid search.

        Args:
            query: Natural language query string.
            n_results: Maximum number of results to return.
            city: Optional city filter (e.g., "臺北市").
            category: Optional category filter (e.g., "sightseeing").
            indoor_outdoor: Optional "indoor" / "outdoor" filter.
            family_suitability: Optional family suitability filter.
            min_score: Minimum similarity score (0-1), lower = more permissive.

        Returns:
            List of RetrievalResult sorted by relevance (highest score first).
        """
        where = self._build_where(
            city=city,
            category=category,
            indoor_outdoor=indoor_outdoor,
            family_suitability=family_suitability,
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
            distance = distances[i] if i < len(distances) else 1.0
            score = max(0.0, 1.0 - distance)  # cosine distance -> similarity
            if score < min_score:
                continue
            retrievals.append(
                RetrievalResult(
                    id=doc_id,
                    document=documents[i] if i < len(documents) else "",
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

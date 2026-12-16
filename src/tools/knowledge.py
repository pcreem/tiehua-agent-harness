"""Knowledge Search Tool (search_knowledge) using RAG hybrid retrieval.

Provides semantic search over the attraction knowledge base with optional
structured metadata filtering (city, category, indoor_outdoor, etc.).
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from src.rag.retriever import HybridRetriever
from src.tools.base import BaseTool, ToolResult


class KnowledgeSearchInput(BaseModel):
    """Input schema for knowledge search tool."""
    query: str = Field(..., description="Natural language search query (e.g., '下雨天室內景點', '親子溫泉')")
    city: Optional[str] = Field(default=None, description="Optional city filter (e.g., '臺北市')")
    category: Optional[str] = Field(default=None, description="Optional category filter (e.g., '文化資產類', '溫泉類', '藝文場館類')")
    indoor_outdoor: Optional[str] = Field(default=None, description="Optional 'indoor' / 'outdoor' filter")
    family_suitability: Optional[str] = Field(default=None, description="Optional family suitability filter")
    language: str = Field(default="zh-TW", description="Response language: zh-TW, en, ja")
    limit: int = Field(default=10, description="Maximum number of results", ge=1, le=50)


class KnowledgeResultItem(BaseModel):
    """Single knowledge search result item."""
    id: str
    name: str
    city: str
    district: Optional[str] = None
    category: str
    tags: List[str] = []
    indoor_outdoor: Optional[str] = None
    family_suitability: Optional[str] = None
    text: str
    score: float
    distance: float


class KnowledgeSearchOutput(BaseModel):
    """Output schema for knowledge search tool."""
    query: str
    results: List[KnowledgeResultItem]
    count: int
    source: str = "rag_vector_store"
    language: str = "zh-TW"


class KnowledgeSearchTool(BaseTool[KnowledgeSearchInput, KnowledgeSearchOutput]):
    """Semantic knowledge search over attraction data using hybrid retrieval."""

    name = "search_knowledge"
    description = "Semantic search over attraction knowledge base (supports city/category/indoor_outdoor filters)"
    input_schema = KnowledgeSearchInput
    output_schema = KnowledgeSearchOutput

    def __init__(self, collection_name: str = "attractions", persist_directory: str | None = None):
        super().__init__()
        self._retriever: Optional[HybridRetriever] = None
        self._collection_name = collection_name
        self._persist_directory = persist_directory or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "data",
            "chroma",
        )

    def _get_retriever(self) -> HybridRetriever:
        if self._retriever is None:
            self._retriever = HybridRetriever(
                collection_name=self._collection_name,
                persist_directory=self._persist_directory,
            )
        return self._retriever

    def execute(self, input: KnowledgeSearchInput) -> ToolResult[KnowledgeSearchOutput]:
        """Execute the knowledge search."""
        query = input.query.strip()
        if not query:
            return ToolResult.fail(
                error_type="invalid_input",
                message="Query must not be empty",
                retryable=False,
            )

        try:
            retriever = self._get_retriever()
            results = retriever.retrieve(
                query=query,
                n_results=input.limit,
                city=input.city,
                category=input.category,
                indoor_outdoor=input.indoor_outdoor,
                family_suitability=input.family_suitability,
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult.fail(
                error_type="retrieval_error",
                message=f"Knowledge search failed: {str(exc)}",
                retryable=True,
            )

        items: List[KnowledgeResultItem] = []
        for r in results:
            meta = r.metadata
            items.append(
                KnowledgeResultItem(
                    id=r.id,
                    name=meta.get("name", ""),
                    city=meta.get("city", ""),
                    district=meta.get("district") or None,
                    category=meta.get("category", ""),
                    tags=self._parse_tags(meta.get("tags", "[]")),
                    indoor_outdoor=meta.get("indoor_outdoor") or None,
                    family_suitability=meta.get("family_suitability") or None,
                    text=r.document,
                    score=r.score,
                    distance=r.distance,
                )
            )

        output = KnowledgeSearchOutput(
            query=query,
            results=items,
            count=len(items),
            language=input.language,
        )

        return ToolResult.ok(output)

    @staticmethod
    def _parse_tags(tags_value: Any) -> List[str]:
        """Parse tags field which may be a JSON string or list."""
        if isinstance(tags_value, list):
            return [str(t) for t in tags_value]
        if isinstance(tags_value, str):
            try:
                import json
                parsed = json.loads(tags_value)
                if isinstance(parsed, list):
                    return [str(t) for t in parsed]
            except (json.JSONDecodeError, ValueError):
                return [tags_value] if tags_value else []
        return []


# Backward compatibility function
def search_knowledge(
    query: str,
    city: Optional[str] = None,
    category: Optional[str] = None,
    indoor_outdoor: Optional[str] = None,
    language: str = "zh-TW",
    limit: int = 10,
) -> dict:
    """Backward compatible function wrapper."""
    tool = KnowledgeSearchTool()
    result = tool(
        KnowledgeSearchInput(
            query=query,
            city=city,
            category=category,
            indoor_outdoor=indoor_outdoor,
            language=language,
            limit=limit,
        )
    )
    if result.success:
        data = result.data.model_dump()
        data["success"] = True
        return data
    else:
        return {
            "success": False,
            "error_type": result.error.type if result.error else "unknown",
            "message": result.error.message if result.error else "Unknown error",
        }

"""Unit tests for KnowledgeSearchTool (search_knowledge)."""

import os

import pytest

from src.tools.knowledge import KnowledgeSearchTool, search_knowledge
from src.tools import get_tool_registry

_DEFAULT_CHROMA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "chroma",
)

_DATA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "processed",
    "attractions.json",
)


@pytest.fixture(scope="module", autouse=True)
def ensure_ingested():
    """Ensure the real attractions dataset is ingested into the default chroma dir."""
    from src.rag.ingestion import rebuild

    if os.path.exists(_DATA_PATH):
        rebuild(
            data_path=_DATA_PATH,
            collection_name="attractions",
            persist_directory=_DEFAULT_CHROMA_DIR,
        )


class TestKnowledgeSearchTool:
    """Tests for KnowledgeSearchTool."""

    def test_tool_registered(self):
        """Test that search_knowledge is in the global registry."""
        registry = get_tool_registry()
        assert registry.get("search_knowledge") is not None

    def test_execute_empty_query(self):
        """Test that empty query returns failure."""
        tool = KnowledgeSearchTool()
        result = tool(KnowledgeSearchTool.input_schema(query=""))
        assert result.success is False
        assert result.error.type == "invalid_input"

    def test_execute_success(self):
        """Test successful search with real data."""
        tool = KnowledgeSearchTool()
        result = tool(
            KnowledgeSearchTool.input_schema(
                query="下雨天室內景點",
                city="臺北市",
                indoor_outdoor="indoor",
                limit=5,
            )
        )
        assert result.success is True
        assert result.data.count > 0
        for item in result.data.results:
            assert item.name
            assert item.city == "臺北市"
            assert item.indoor_outdoor == "indoor"

    def test_backward_compatible_function(self):
        """Test search_knowledge() convenience function."""
        r = search_knowledge("溫泉放鬆", limit=3)
        assert r["success"] is True
        assert r["count"] > 0
        assert "results" in r

    def test_result_structure(self):
        """Test that result items have expected fields."""
        tool = KnowledgeSearchTool()
        result = tool(
            KnowledgeSearchTool.input_schema(
                query="親子活動",
                limit=3,
            )
        )
        assert result.success is True
        item = result.data.results[0]
        assert item.id
        assert item.name
        assert item.city
        assert item.category
        assert isinstance(item.tags, list)
        assert 0.0 <= item.score <= 1.0
        assert isinstance(item.text, str)

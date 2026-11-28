"""Unit tests for RAG retrieval pipeline."""

import os
import shutil
import tempfile

import pytest

from src.rag.embeddings import get_embedding_model
from src.rag.vectorstore import VectorStore
from src.rag.retriever import HybridRetriever
from src.rag.ingestion import ingest, rebuild

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="rag_test_")
_TEST_CHROMA_DIR = os.path.join(_TEST_DATA_DIR, "chroma")
_TEST_DATA_PATH = os.path.join(_TEST_DATA_DIR, "test_attractions.json")


@pytest.fixture(scope="module")
def sample_data():
    """Create a small sample attractions JSON for testing."""
    data = {
        "metadata": {"source": "test", "last_updated": "2026-01-01"},
        "attractions": [
            {
                "id": "test_001",
                "name": "台北101",
                "city": "臺北市",
                "district": "信義區",
                "category": "sightseeing",
                "tags": ["landmark", "indoor", "shopping"],
                "description": "台北地標摩天大樓，設有觀景台與商場，適合全天候參觀。",
                "indoor_outdoor": "indoor",
                "family_suitability": "general",
                "is_free": False,
                "source": "test",
            },
            {
                "id": "test_002",
                "name": "陽明山國家公園",
                "city": "臺北市",
                "district": "士林區",
                "category": "nature",
                "tags": ["hiking", "nature", "outdoor"],
                "description": "國家公園，適合步道健行與賞景，屬於戶外景點。",
                "indoor_outdoor": "outdoor",
                "family_suitability": "general",
                "is_free": True,
                "source": "test",
            },
            {
                "id": "test_003",
                "name": "國立故宮博物院",
                "city": "臺北市",
                "district": "士林區",
                "category": "sightseeing",
                "tags": ["museum", "culture", "indoor"],
                "description": "世界級博物館，收藏中國文物，室內展覽適合雨天參觀。",
                "indoor_outdoor": "indoor",
                "family_suitability": "general",
                "is_free": False,
                "source": "test",
            },
            {
                "id": "test_004",
                "name": "北投溫泉",
                "city": "臺北市",
                "district": "北投區",
                "category": "activity",
                "tags": ["hot spring", "relaxation", "indoor", "outdoor"],
                "description": "溫泉泡湯區，適合親子與長輩放鬆，有室內湯屋與露天池。",
                "indoor_outdoor": "indoor",
                "family_suitability": "family",
                "is_free": False,
                "source": "test",
            },
        ],
    }
    os.makedirs(_TEST_DATA_DIR, exist_ok=True)
    with open(_TEST_DATA_PATH, "w", encoding="utf-8") as f:
        import json
        json.dump(data, f, ensure_ascii=False)
    yield data
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


class TestEmbeddingModel:
    """Tests for embedding model."""

    def test_encode_single_text(self):
        model = get_embedding_model()
        vec = model.encode("台北101")[0]
        assert isinstance(vec, list)
        assert len(vec) > 0
        for x in vec:
            float(x)  # should be convertible to float

    def test_encode_multiple_texts(self):
        model = get_embedding_model()
        vecs = model.encode(["台北101", "陽明山"])
        assert len(vecs) == 2
        assert len(vecs[0]) == len(vecs[1])

    def test_normalized_vectors(self):
        model = get_embedding_model()
        vec = model.encode("test", normalize=True)[0]
        import math
        norm = math.sqrt(sum(x * x for x in vec))
        assert abs(norm - 1.0) < 1e-5


class TestVectorStore:
    """Tests for ChromaDB vector store."""

    @pytest.fixture(autouse=True)
    def setup_store(self):
        self.store = VectorStore(
            collection_name="test_attractions",
            persist_directory=_TEST_CHROMA_DIR,
        )
        self.store.reset()
        yield
        self.store.reset()

    def test_add_and_count(self):
        self.store.add_documents(
            ids=["a", "b"],
            documents=["台北101 是地標", "陽明山 是自然景點"],
            metadatas=[{"city": "臺北市", "category": "sightseeing"}, {"city": "臺北市", "category": "nature"}],
        )
        assert self.store.count() == 2

    def test_query_semantic(self):
        self.store.add_documents(
            ids=["a", "b", "c"],
            documents=[
                "台北101 室內商場與觀景台",
                "陽明山 戶外健行步道",
                "故宮博物院 室內文物展覽",
            ],
            metadatas=[
                {"city": "臺北市", "indoor_outdoor": "indoor"},
                {"city": "臺北市", "indoor_outdoor": "outdoor"},
                {"city": "臺北市", "indoor_outdoor": "indoor"},
            ],
        )
        results = self.store.query("室內景點", n_results=3)
        assert len(results["ids"][0]) == 3
        # First result should be most similar to "室內景點"
        assert "室內" in results["documents"][0][0] or "商場" in results["documents"][0][0] or "文物" in results["documents"][0][0]

    def test_query_with_where_filter(self):
        self.store.add_documents(
            ids=["a", "b"],
            documents=["台北101 室內商場", "陽明山 戶外步道"],
            metadatas=[
                {"city": "臺北市", "indoor_outdoor": "indoor"},
                {"city": "臺北市", "indoor_outdoor": "outdoor"},
            ],
        )
        results = self.store.query(
            "景點", n_results=5, where={"indoor_outdoor": {"$eq": "indoor"}}
        )
        ids = results["ids"][0]
        assert all(meta.get("indoor_outdoor") == "indoor" for meta in results["metadatas"][0])


class TestHybridRetriever:
    """Tests for hybrid retriever."""

    @pytest.fixture(autouse=True)
    def setup_retriever(self):
        self.retriever = HybridRetriever(
            collection_name="test_retriever",
            persist_directory=_TEST_CHROMA_DIR,
        )
        self.retriever.store.reset()
        yield
        self.retriever.store.reset()

    def test_retrieve_with_city_filter(self):
        self.retriever.store.add_documents(
            ids=["a", "b"],
            documents=["台北101 室內地標景點", "陽明山 戶外國家公園"],
            metadatas=[
                {"id": "a", "name": "台北101", "city": "臺北市", "category": "sightseeing", "indoor_outdoor": "indoor", "family_suitability": "general", "tags": "[]", "is_free": "false", "source": "test"},
                {"id": "b", "name": "陽明山", "city": "臺北市", "category": "nature", "indoor_outdoor": "outdoor", "family_suitability": "general", "tags": "[]", "is_free": "true", "source": "test"},
            ],
        )
        results = self.retriever.retrieve(
            query="室內景點", city="臺北市", indoor_outdoor="indoor", n_results=5
        )
        assert len(results) >= 1
        assert all(r.metadata["indoor_outdoor"] == "indoor" for r in results)

    def test_retrieve_fallback_to_semantic(self):
        self.retriever.store.add_documents(
            ids=["a"],
            documents=["台北101 室內地標景點"],
            metadatas=[
                {"id": "a", "name": "台北101", "city": "臺北市", "category": "sightseeing", "indoor_outdoor": "indoor", "family_suitability": "general", "tags": "[]", "is_free": "false", "source": "test"},
            ],
        )
        # Filter for non-existent city should fall back to semantic
        results = self.retriever.retrieve(
            query="景點", city="不存在的城市", n_results=5
        )
        assert len(results) >= 1

    def test_score_range(self):
        self.retriever.store.add_documents(
            ids=["a"],
            documents=["台北101 室內地標景點"],
            metadatas=[
                {"id": "a", "name": "台北101", "city": "臺北市", "category": "sightseeing", "indoor_outdoor": "indoor", "family_suitability": "general", "tags": "[]", "is_free": "false", "source": "test"},
            ],
        )
        results = self.retriever.retrieve(query="台北101", n_results=1)
        assert len(results) == 1
        assert 0.0 <= results[0].score <= 1.0


class TestIngestion:
    """Tests for ingestion pipeline."""

    def test_ingest_sample_data(self, sample_data):
        result = ingest(
            data_path=_TEST_DATA_PATH,
            collection_name="test_ingest",
            persist_directory=_TEST_CHROMA_DIR,
            reset=True,
        )
        assert result["status"] == "ok"
        assert result["count"] == 4

    def test_rebuild_alias(self, sample_data):
        result = rebuild(
            data_path=_TEST_DATA_PATH,
            collection_name="test_rebuild",
            persist_directory=_TEST_CHROMA_DIR,
        )
        assert result["status"] == "ok"
        assert result["count"] == 4

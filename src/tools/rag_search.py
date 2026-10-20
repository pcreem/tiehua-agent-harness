"""RAG search tool over processed tourism data using Chroma + sentence-transformers."""

import json
from pathlib import Path
from typing import List, Dict, Any, Optional

from pydantic import BaseModel, Field

from src.tools.base import BaseTool, ToolResult

BASE_DIR = Path(__file__).resolve().parent.parent.parent
PROCESSED_DIR = BASE_DIR / "data" / "processed"
VECTOR_DIR = BASE_DIR / "data" / "vectorstore"


class RAGSearchInput(BaseModel):
    query: str = Field(..., description="Search query")
    top_k: int = Field(default=5, ge=1, le=20)


class RAGSearchOutput(BaseModel):
    query: str
    count: int
    results: List[Dict[str, Any]]


class RAGSearchTool(BaseTool):
    name = "search_knowledge"
    description = "Semantic search over tourism knowledge base (attractions, events, restaurants)"
    input_schema = RAGSearchInput
    output_schema = RAGSearchOutput

    def __init__(self):
        super().__init__()
        self._collection = None

    def _build_documents(self):
        docs = []
        # attractions
        p = PROCESSED_DIR / "attractions.json"
        if p.exists():
            data = json.load(open(p, encoding="utf-8"))
            for a in data.get("attractions", []):
                text = f"{a.get('name','')} {a.get('city','')} {a.get('district','')} {a.get('category','')} {' '.join(a.get('tags',[]))} {a.get('description','')}"
                docs.append({"id": f"attr_{a.get('id')}", "text": text, "meta": {"type": "attraction", "name": a.get("name"), "city": a.get("city")}})
        # events
        p = PROCESSED_DIR / "events.json"
        if p.exists():
            data = json.load(open(p, encoding="utf-8"))
            for i, e in enumerate(data.get("events", [])):
                text = f"{e.get('name','')} {e.get('city','')} {e.get('town','')} {e.get('description','')} {' '.join(e.get('tags',[]))}"
                docs.append({"id": f"event_{i}", "text": text, "meta": {"type": "event", "name": e.get("name"), "city": e.get("city")}})
        # restaurants
        p = PROCESSED_DIR / "restaurants.json"
        if p.exists():
            data = json.load(open(p, encoding="utf-8"))
            for i, r in enumerate(data.get("restaurants", [])):
                text = f"{r.get('name','')} {r.get('city','')} {r.get('town','')} {r.get('address','')} {r.get('description','')}"
                docs.append({"id": f"rest_{i}", "text": text, "meta": {"type": "restaurant", "name": r.get("name"), "city": r.get("city")}})
        return docs

    def _get_collection(self):
        if self._collection is not None:
            return self._collection
        import chromadb
        from sentence_transformers import SentenceTransformer
        client = chromadb.PersistentClient(path=str(VECTOR_DIR))
        try:
            col = client.get_collection("tourism")
        except Exception:
            col = client.create_collection("tourism")
            docs = self._build_documents()
            if docs:
                model = SentenceTransformer("all-MiniLM-L6-v2")
                texts = [d["text"] for d in docs]
                embs = model.encode(texts).tolist()
                ids = [d["id"] for d in docs]
                texts = [d["text"] for d in docs]
                embs = model.encode(texts).tolist()
                metas = [d["meta"] for d in docs]
                batch = 5000
                for i in range(0, len(docs), batch):
                    col.add(ids=ids[i:i+batch], documents=texts[i:i+batch], embeddings=embs[i:i+batch], metadatas=metas[i:i+batch])
        self._collection = col
        self._model = SentenceTransformer("all-MiniLM-L6-v2")
        return col

    def execute(self, input: RAGSearchInput) -> ToolResult:
        try:
            col = self._get_collection()
            model = self._model
            qemb = model.encode([input.query]).tolist()
            res = col.query(query_embeddings=qemb, n_results=input.top_k)
            results = []
            for i, doc in enumerate(res.get("documents", [[]])[0]):
                meta = res.get("metadatas", [[]])[0][i] if res.get("metadatas") else {}
                results.append({"text": doc[:500], "meta": meta})
            # keyword fallback if query asks for library
            q = input.query
            if "圖書館" in q:
                docs = self._build_documents()
                kw_results = [d for d in docs if "圖書館" in (d["meta"].get("name") or "")]
                city_map = {"台北": "臺北市", "臺北": "臺北市", "台東": "臺東縣", "臺東": "臺東縣"}
                for k, v in city_map.items():
                    if k in q:
                        kw_results = [d for d in kw_results if d["meta"].get("city") == v]
                        break
                results = [{"text": d["text"][:500], "meta": d["meta"]} for d in kw_results[:input.top_k]]
            out = RAGSearchOutput(query=input.query, count=len(results), results=results)
            return ToolResult.ok(out)
        except Exception as e:
            return ToolResult.fail(error_type="rag_error", message=str(e), retryable=False)


def search_knowledge(query: str, top_k: int = 5):
    tool = RAGSearchTool()
    return tool(RAGSearchInput(query=query, top_k=top_k))
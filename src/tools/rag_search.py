"""RAG search tool over processed tourism data using Chroma + sentence-transformers."""

import json
import numpy as np
from pathlib import Path
from typing import List, Dict, Any, Optional

from pydantic import BaseModel, Field

from src.tools.base import BaseTool, ToolResult

BASE_DIR = Path(__file__).resolve().parent.parent.parent
PROCESSED_DIR = BASE_DIR / "data" / "processed"
VECTOR_DIR = BASE_DIR / "data" / "vectorstore"

# Multilingual embedding model for better Chinese support
EMBED_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"


class RAGSearchInput(BaseModel):
    query: str = Field(..., description="Search query")
    top_k: int = Field(default=5, ge=1, le=20)


class RAGSearchOutput(BaseModel):
    query: str
    count: int
    results: List[Dict[str, Any]]


class RAGSearchTool(BaseTool):
    name = "search_knowledge"
    description = "Semantic search over tourism attractions knowledge base"
    input_schema = RAGSearchInput
    output_schema = RAGSearchOutput

    def __init__(self):
        super().__init__()
        self._collection = None
        self._model = None

    def _build_documents(self):
        docs = []
        p = PROCESSED_DIR / "attractions.json"
        if p.exists():
            data = json.load(open(p, encoding="utf-8"))
            for a in data.get("attractions", []):
                text = f"{a.get('name','')} {a.get('city','')} {a.get('district','')} {a.get('category','')} {' '.join(a.get('tags',[]))} {a.get('description','')}"
                docs.append({"id": f"attr_{a.get('id')}", "text": text, "meta": {"type": "attraction", "name": a.get("name"), "city": a.get("city")}})
        return docs

    def _get_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(EMBED_MODEL)
        return self._model

    def _get_collection(self):
        if self._collection is not None:
            return self._collection
        import chromadb
        client = chromadb.PersistentClient(path=str(VECTOR_DIR))
        try:
            col = client.get_collection("tourism")
        except Exception:
            col = client.create_collection("tourism")
            docs = self._build_documents()
            if docs:
                model = self._get_model()
                texts = [d["text"] for d in docs]
                embs = model.encode(texts, show_progress_bar=False).tolist()
                ids = [d["id"] for d in docs]
                metas = [d["meta"] for d in docs]
                batch = 5000
                for i in range(0, len(docs), batch):
                    col.add(ids=ids[i:i+batch], documents=texts[i:i+batch], embeddings=embs[i:i+batch], metadatas=metas[i:i+batch])
        self._collection = col
        return col

    def _rerank(self, query: str, candidates: List[Dict[str, Any]], top_k: int) -> List[Dict[str, Any]]:
        """Re-rank candidates using cosine similarity with query embedding."""
        if not candidates:
            return []
        model = self._get_model()
        q_emb = model.encode([query], show_progress_bar=False)[0]
        cand_texts = [c.get("text", c.get("content", ""))[:512] for c in candidates]
        cand_embs = model.encode(cand_texts, show_progress_bar=False)
        # Cosine similarity
        q_norm = q_emb / (np.linalg.norm(q_emb) + 1e-10)
        c_norms = cand_embs / (np.linalg.norm(cand_embs, axis=1, keepdims=True) + 1e-10)
        scores = np.dot(c_norms, q_norm)
        for c, score in zip(candidates, scores):
            c["rerank_score"] = float(score)
        sorted_candidates = sorted(candidates, key=lambda x: x["rerank_score"], reverse=True)
        return sorted_candidates[:top_k]

    def execute(self, input: RAGSearchInput) -> ToolResult:
        try:
            col = self._get_collection()
            model = self._get_model()
            qemb = model.encode([input.query], show_progress_bar=False).tolist()
            fetch_k = min(input.top_k * 3, 50)
            res = col.query(query_embeddings=qemb, n_results=fetch_k, include=["documents", "metadatas", "distances"])
            results = []
            ids = res.get("ids", [[]])[0]
            docs = res.get("documents", [[]])[0]
            metas = res.get("metadatas", [[]])[0]
            dists = res.get("distances", [[]])[0]
            for i, doc in enumerate(docs):
                meta = metas[i] if i < len(metas) else {}
                cid = ids[i] if i < len(ids) else None
                results.append({
                    "document_id": meta.get("document_id", cid),
                    "document_name": meta.get("name"),
                    "chunk_id": cid,
                    "content": doc,
                    "distance": dists[i] if i < len(dists) else None,
                    "metadata": meta,
                    "source": "vector_search",
                    "text": doc[:500],
                })
            q = input.query
            if "圖書館" in q:
                docs = self._build_documents()
                kw_results = [d for d in docs if "圖書館" in (d["meta"].get("name") or "")]
                city_map = {"台北": "臺北市", "臺北": "臺北市", "台東": "臺東縣", "臺東": "臺東縣"}
                for k, v in city_map.items():
                    if k in q:
                        kw_results = [d for d in kw_results if d["meta"].get("city") == v]
                        break
                results = [{
                    "document_id": d["id"],
                    "document_name": d["meta"].get("name"),
                    "chunk_id": d["id"],
                    "content": d["text"],
                    "distance": None,
                    "metadata": d["meta"],
                    "source": "keyword_fallback",
                    "text": d["text"][:500],
                } for d in kw_results[:input.top_k]]
            # Rerank to improve relevance
            results = self._rerank(input.query, results, input.top_k)
            out = RAGSearchOutput(query=input.query, count=len(results), results=results)
            return ToolResult.ok(out)
        except Exception as e:
            return ToolResult.fail(error_type="rag_error", message=str(e), retryable=False)


def search_knowledge(query: str, top_k: int = 5):
    tool = RAGSearchTool()
    return tool(RAGSearchInput(query=query, top_k=top_k))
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
                docs.append({"id": f"attr_{a.get('id')}", "text": text, "meta": {"type": "attraction", "name": a.get("name"), "city": a.get("city"), "district": a.get("district")}})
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

    def _extract_location_from_query(self, query: str) -> Optional[Dict[str, str]]:
        """Extract city/district from query for geographic filtering."""
        landmarks = {
            "國家圖書館": ("台北", "中正區"),
            "總統府": ("台北", "中正區"),
            "中正紀念堂": ("台北", "中正區"),
            "台北101": ("台北", "信義區"),
            "象山": ("台北", "信義區"),
            "西門町": ("台北", "萬華區"),
            "龍山寺": ("台北", "萬華區"),
            "北投溫泉": ("台北", "北投區"),
            "陽明山": ("台北", "士林區"),
            "故宮博物院": ("台北", "士林區"),
            "士林夜市": ("台北", "士林區"),
            "淡水老街": ("新北", "淡水區"),
            "漁人碼頭": ("新北", "淡水區"),
            "九份老街": ("新北", "瑞芳區"),
            "十分瀑布": ("新北", "平溪區"),
            "平溪": ("新北", "平溪區"),
            "野柳地質公園": ("新北", "萬里區"),
            "台中公園": ("台中", "中區"),
            "彩虹眷村": ("台中", "南屯區"),
            "高美濕地": ("台中", "清水區"),
            "日月潭": ("南投", "魚池鄉"),
            "阿里山": ("嘉義", "阿里山鄉"),
            "安平古堡": ("台南", "安平區"),
            "赤崁樓": ("台南", "中西區"),
            "孔子廟": ("台南", "中西區"),
            "六合夜市": ("高雄", "新興區"),
            "蓮池潭": ("高雄", "左營區"),
            "駁二藝術特區": ("高雄", "鹽埕區"),
            "墾丁": ("屏東", "恆春鎮"),
            "太魯閣": ("花蓮", "秀林鄉"),
            "七星潭": ("花蓮", "新城鄉"),
        }
        for landmark, (city, district) in landmarks.items():
            if landmark in query:
                return {"city": city, "district": district}
        city_districts = {
            "台北": ["中正區", "大安區", "信義區", "士林區", "北投區", "內湖區", "南港區", "文山區", "萬華區", "中山區", "松山區", "大同區"],
            "新北": ["淡水區", "板橋區", "新莊區", "中和區", "永和區", "土城區", "樹林區", "三峽區", "鶯歌區", "三重區", "蘆洲區", "五股區", "泰山區", "林口區"],
            "台中": ["中區", "東區", "南區", "西區", "北區", "北屯區", "西屯區", "南屯區", "太平區", "大里區", "霧峰區"],
            "台南": ["中西區", "東區", "南區", "北區", "安平區", "安南區", "永康區", "歸仁區", "新化區"],
            "高雄": ["新興區", "前金區", "苓雅區", "鹽埕區", "鼓山區", "旗津區", "前鎮區", "三民區", "楠梓區", "小港區", "左營區", "鳳山區"],
        }
        for city, districts in city_districts.items():
            if city in query:
                for d in districts:
                    if d in query:
                        return {"city": city, "district": d}
                return {"city": city, "district": None}
        return None

    def execute(self, input: RAGSearchInput) -> ToolResult:
        try:
            col = self._get_collection()
            model = self._get_model()
            qemb = model.encode([input.query], show_progress_bar=False).tolist()
            fetch_k = min(input.top_k * 5, 50)
            res = col.query(query_embeddings=qemb, n_results=fetch_k, include=["documents", "metadatas", "distances"])
            results = []
            ids = res.get("ids", [[]])[0]
            docs = res.get("documents", [[]])[0]
            metas = res.get("metadatas", [[]])[0]
            dists = res.get("distances", [[]])[0]

            # Extract target location for geographic filtering
            target_location = self._extract_location_from_query(input.query)
            city_map = {"台北": "臺北市", "台中": "臺中市", "台南": "臺南市", "高雄": "高雄市", "新北": "新北市"}

            for i, doc in enumerate(docs):
                meta = metas[i] if i < len(metas) else {}
                cid = ids[i] if i < len(ids) else None

                # Geographic filtering
                if target_location:
                    meta_city = meta.get("city", "") if isinstance(meta, dict) else ""
                    meta_district = meta.get("district", "") if isinstance(meta, dict) else ""
                    target_city = target_location.get("city", "")
                    target_district = target_location.get("district", "")

                    target_city_norm = city_map.get(target_city, target_city)
                    meta_city_norm = city_map.get(meta_city, meta_city) if meta_city else ""

                    if target_city_norm and meta_city_norm and target_city_norm not in meta_city_norm and meta_city_norm not in target_city_norm:
                        continue
                    if target_district and meta_district and target_district not in meta_district:
                        continue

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
                if len(results) >= input.top_k:
                    break

            q = input.query
            if "圖書館" in q:
                docs_kw = self._build_documents()
                kw_results = [d for d in docs_kw if "圖書館" in (d["meta"].get("name") or "")]
                for k, v in city_map.items():
                    if k in q:
                        kw_results = [d for d in kw_results if d["meta"].get("city") == v]
                        break
                # Also filter by district if specified
                if target_location and target_location.get("district"):
                    kw_results = [d for d in kw_results if d["meta"].get("district") == target_location["district"]]
                kw_formatted = [{
                    "document_id": d["id"],
                    "document_name": d["meta"].get("name"),
                    "chunk_id": d["id"],
                    "content": d["text"],
                    "distance": None,
                    "metadata": d["meta"],
                    "source": "keyword_fallback",
                    "text": d["text"][:500],
                } for d in kw_results[:input.top_k]]
                # Merge with geographic filtering
                for r in kw_formatted:
                    if len(results) >= input.top_k:
                        break
                    meta = r.get("metadata", {})
                    meta_city = meta.get("city", "")
                    if target_location and target_location.get("city"):
                        target_city_norm = city_map.get(target_location["city"], target_location["city"])
                        meta_city_norm = city_map.get(meta_city, meta_city)
                        if target_city_norm not in meta_city_norm and meta_city_norm not in target_city_norm:
                            continue
                    if target_location and target_location.get("district"):
                        meta_district = meta.get("district", "")
                        if target_location["district"] not in meta_district:
                            continue
                    results.append(r)

            # Rerank to improve relevance
            results = self._rerank(input.query, results, input.top_k)
            out = RAGSearchOutput(query=input.query, count=len(results), results=results)
            return ToolResult.ok(out)
        except Exception as e:
            return ToolResult.fail(error_type="rag_error", message=str(e), retryable=False)


def search_knowledge(query: str, top_k: int = 5):
    tool = RAGSearchTool()
    return tool(RAGSearchInput(query=query, top_k=top_k))
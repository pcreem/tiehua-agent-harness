"""RAG ingestion pipeline: load attractions JSON, chunk, embed, store.

Reads from data/processed/attractions.json and writes to ChromaDB.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List

from src.rag.vectorstore import VectorStore

logger = logging.getLogger("rag.ingestion")

_DEFAULT_DATA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "processed",
    "attractions.json",
)


def _document_text(attr: Dict[str, Any]) -> str:
    """Build a searchable text chunk from an attraction record."""
    parts: List[str] = []

    name = attr.get("name", "")
    if name:
        parts.append(f"景點名稱：{name}")

    city = attr.get("city", "")
    district = attr.get("district", "")
    if city:
        parts.append(f"地點：{city}" + (f"{district}" if district else ""))

    category = attr.get("category", "")
    if category:
        parts.append(f"類別：{category}")

    tags = attr.get("tags", [])
    if tags:
        parts.append(f"標籤：{', '.join(tags)}")

    indoor_outdoor = attr.get("indoor_outdoor", "")
    if indoor_outdoor:
        parts.append(f"場域：{indoor_outdoor}")

    family_suitability = attr.get("family_suitability", "")
    if family_suitability:
        parts.append(f"適用對象：{family_suitability}")

    service_status = attr.get("service_status")
    if service_status is not None:
        status_map = {0: "正常營運", 1: "正常營運", 3: "封閉或暫停營業"}
        parts.append(f"服務狀態：{status_map.get(service_status, '未知')}")

    description = attr.get("description", "")
    if description:
        parts.append(f"描述：{description}")

    fee_info = attr.get("fee_info", "")
    if fee_info:
        parts.append(f"費用：{fee_info}")

    map_urls = attr.get("map_urls", [])
    if map_urls:
        parts.append(f"地圖連結：{', '.join(map_urls)}")

    service_times = attr.get("service_times", [])
    if service_times:
        st_parts = []
        for st in service_times:
            st_parts.append(
                f"{st.get('name','')}({st.get('days','')} {st.get('start_time','')}-{st.get('end_time','')})"
            )
        parts.append(f"營業時間：{'; '.join(st_parts)}")

    suspension_note = attr.get("suspension_note")
    if suspension_note:
        parts.append(f"暫停營運提醒：{suspension_note.get('message','')}")

    return "\n".join(parts)


def _metadata(attr: Dict[str, Any]) -> Dict[str, Any]:
    """Extract filterable metadata fields."""
    return {
        "id": attr.get("id", ""),
        "name": attr.get("name", ""),
        "city": attr.get("city", ""),
        "district": attr.get("district", ""),
        "category": attr.get("category", ""),
        "indoor_outdoor": attr.get("indoor_outdoor", ""),
        "family_suitability": attr.get("family_suitability", ""),
        "tags": json.dumps(attr.get("tags", []), ensure_ascii=False),
        "is_free": str(attr.get("is_free", "")),
        "source": attr.get("source", ""),
        "service_status": str(attr.get("service_status", "")),
        "map_urls": json.dumps(attr.get("map_urls", []), ensure_ascii=False),
        "service_times": json.dumps(attr.get("service_times", []), ensure_ascii=False),
        "suspension_note": json.dumps(attr.get("suspension_note") or {}, ensure_ascii=False),
    }


def ingest(
    data_path: str = _DEFAULT_DATA_PATH,
    collection_name: str = "attractions",
    persist_directory: str | None = None,
    reset: bool = False,
) -> Dict[str, Any]:
    """Run the full ingestion pipeline.

    Args:
        data_path: Path to attractions JSON file.
        collection_name: ChromaDB collection name.
        persist_directory: ChromaDB persistence directory (defaults to data/chroma).
        reset: Whether to delete and recreate the collection before ingesting.

    Returns:
        A summary dict with document count and status.
    """
    if not os.path.exists(data_path):
        raise FileNotFoundError(f"Attraction data file not found: {data_path}")

    with open(data_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    attractions: List[Dict[str, Any]] = data.get("attractions", [])
    if not attractions:
        return {"status": "empty", "count": 0, "message": "No attractions in data file"}

    store = VectorStore(
        collection_name=collection_name,
        persist_directory=persist_directory or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "data",
            "chroma",
        ),
    )

    if reset:
        store.reset()

    ids: List[str] = []
    documents: List[str] = []
    metadatas: List[Dict[str, Any]] = []

    for attr in attractions:
        aid = attr.get("id")
        if not aid:
            continue
        ids.append(aid)
        documents.append(_document_text(attr))
        metadatas.append(_metadata(attr))

    store.add_documents(ids=ids, documents=documents, metadatas=metadatas)

    logger.info("Ingested %d attractions into collection '%s'", len(ids), collection_name)

    return {
        "status": "ok",
        "count": len(ids),
        "collection": collection_name,
        "message": f"Ingested {len(ids)} attractions",
    }


def rebuild(
    data_path: str = _DEFAULT_DATA_PATH,
    collection_name: str = "attractions",
    persist_directory: str | None = None,
) -> Dict[str, Any]:
    """Convenience: reset and re-ingest."""
    return ingest(
        data_path=data_path,
        collection_name=collection_name,
        persist_directory=persist_directory,
        reset=True,
    )

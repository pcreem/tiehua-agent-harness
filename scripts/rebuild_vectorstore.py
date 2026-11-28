"""Rebuild ChromaDB vector store from attractions JSON.

Usage:
    python scripts/rebuild_vectorstore.py

Environment variables:
    RAG_DATA_PATH: Path to attractions JSON (default: data/processed/attractions.json)
    RAG_CHROMA_DIR: ChromaDB persistence directory (default: data/chroma)
    RAG_COLLECTION: Collection name (default: attractions)
"""

from __future__ import annotations

import os
import sys

# Ensure project root and src are importable
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PROJECT_ROOT)

from src.rag.ingestion import rebuild  # noqa: E402


def main() -> None:
    data_path = os.environ.get(
        "RAG_DATA_PATH",
        os.path.join(_PROJECT_ROOT, "data", "processed", "attractions.json"),
    )
    chroma_dir = os.environ.get(
        "RAG_CHROMA_DIR",
        os.path.join(_PROJECT_ROOT, "data", "chroma"),
    )
    collection = os.environ.get("RAG_COLLECTION", "attractions")

    if not os.path.exists(data_path):
        print(f"ERROR: Data file not found: {data_path}", file=sys.stderr)
        sys.exit(1)

    print(f"Rebuilding vector store: {data_path} -> {chroma_dir} ({collection})")
    result = rebuild(
        data_path=data_path,
        collection_name=collection,
        persist_directory=chroma_dir,
    )
    print(f"Status: {result['status']}")
    print(f"Count: {result['count']}")
    print(f"Message: {result['message']}")


if __name__ == "__main__":
    main()

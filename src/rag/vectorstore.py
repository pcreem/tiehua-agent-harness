"""ChromaDB vector store wrapper for attraction documents.

Provides collection management, add/query operations with metadata filtering.
"""

from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, List, Optional

import chromadb
from chromadb.api.models.Collection import Collection

from src.rag.embeddings import get_embedding_model

_DEFAULT_COLLECTION = "attractions"
_DEFAULT_PERSIST_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "chroma",
)


class VectorStore:
    """Thread-safe ChromaDB wrapper for attraction embeddings."""

    def __init__(
        self,
        collection_name: str = _DEFAULT_COLLECTION,
        persist_directory: str = _DEFAULT_PERSIST_DIR,
        embedding_model: str = "paraphrase-multilingual-MiniLM-L12-v2",
    ):
        self.collection_name = collection_name
        self.persist_directory = persist_directory
        self._embedding_model = get_embedding_model(embedding_model)
        self._client: Optional[chromadb.PersistentClient] = None
        self._collection: Optional[Collection] = None
        self._init_lock = threading.Lock()

    def _init_client(self) -> None:
        if self._client is None:
            with self._init_lock:
                if self._client is None:
                    os.makedirs(self.persist_directory, exist_ok=True)
                    self._client = chromadb.PersistentClient(path=self.persist_directory)
                    self._collection = self._client.get_or_create_collection(
                        name=self.collection_name,
                        metadata={"hnsw:space": "cosine"},
                    )

    @property
    def collection(self) -> Collection:
        self._init_client()
        assert self._collection is not None
        return self._collection

    def count(self) -> int:
        """Return the number of documents in the collection."""
        return self.collection.count()

    def add_documents(
        self,
        ids: List[str],
        documents: List[str],
        metadatas: List[Dict[str, Any]],
        batch_size: int = 4000,
    ) -> None:
        """Add documents with embeddings to the collection (batched)."""
        embeddings = self._embedding_model.encode(documents, normalize=True)
        total = len(ids)
        for start in range(0, total, batch_size):
            end = min(start + batch_size, total)
            self.collection.add(
                ids=ids[start:end],
                documents=documents[start:end],
                metadatas=metadatas[start:end],
                embeddings=embeddings[start:end],
            )

    def query(
        self,
        query_text: str,
        n_results: int = 10,
        where: Optional[Dict[str, Any]] = None,
        where_document: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Semantic search with optional metadata filtering.

        Returns a dict with keys: ids, documents, metadatas, distances, embeddings.
        """
        query_embedding = self._embedding_model.encode([query_text], normalize=True)[0]
        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            where=where,
            where_document=where_document,
            include=["documents", "metadatas", "distances"],
        )
        return results

    def delete_collection(self) -> None:
        """Drop the collection (useful for re-ingestion)."""
        self._init_client()
        try:
            self._client.delete_collection(name=self.collection_name)
        except ValueError:
            pass
        self._collection = None

    def reset(self) -> None:
        """Delete and recreate the collection."""
        self.delete_collection()
        self._init_client()
        self._collection = self._client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )

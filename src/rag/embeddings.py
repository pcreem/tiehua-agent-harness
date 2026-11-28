"""Embedding model factory using sentence-transformers.

Supports multilingual models for zh-TW / en / ja queries.
"""

from __future__ import annotations

import threading
from typing import List, Optional

from sentence_transformers import SentenceTransformer

_DEFAULT_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"


class EmbeddingModel:
    """Thread-safe embedding model wrapper."""

    _instances: dict[str, SentenceTransformer] = {}
    _lock = threading.Lock()

    def __init__(self, model_name: str = _DEFAULT_MODEL):
        self.model_name = model_name
        self._model: Optional[SentenceTransformer] = None
        self._load_lock = threading.Lock()

    def _load(self) -> SentenceTransformer:
        if self._model is None:
            with self._load_lock:
                if self._model is None:
                    self._model = SentenceTransformer(self.model_name)
        return self._model

    def encode(self, texts: list[str] | str, normalize: bool = True) -> List[List[float]]:
        """Encode text(s) into embedding vectors.

        Args:
            texts: A single string or a list of strings.
            normalize: Whether to L2-normalize the vectors (useful for cosine similarity).

        Returns:
            A list of embedding vectors (one per input text).
        """
        model = self._load()
        if isinstance(texts, str):
            texts = [texts]
        embeddings = model.encode(
            texts,
            normalize_embeddings=normalize,
            convert_to_numpy=True,
        )
        return embeddings.tolist()


def get_embedding_model(model_name: str = _DEFAULT_MODEL) -> EmbeddingModel:
    """Get a cached embedding model instance."""
    key = model_name
    with EmbeddingModel._lock:
        if key not in EmbeddingModel._instances:
            EmbeddingModel._instances[key] = EmbeddingModel(model_name)
        return EmbeddingModel._instances[key]

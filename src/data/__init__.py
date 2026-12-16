"""Data layer for Taipei tourism agent harness.

Provides semantic mapping and multi-stage retrieval over the attraction dataset.
"""

from .semantic_mapping import SEMANTIC_MAPPING, lookup_semantic, extract_mapping_terms
from .retrieval import MultiStageRetriever, AttractionQuery

__all__ = [
    "SEMANTIC_MAPPING",
    "lookup_semantic",
    "extract_mapping_terms",
    "MultiStageRetriever",
    "AttractionQuery",
]

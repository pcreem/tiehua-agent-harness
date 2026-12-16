"""Data layer for Taipei tourism agent harness.

Provides:
- src/data/semantic_mapping.py    User-term -> official category mapping table
- src/data/retrieval.py           Multi-stage retrieval (exact -> semantic -> relaxation -> FTS5)
- src/data/evidence_builder.py    Field-level evidence (confirmed / unknown)
- src/data/claim_validator.py     Per-claim validation (supported / contradicted / unknown)
- src/data/groundedness_checker.py Fine-grained groundedness (PASS / UNKNOWN / FAIL)
"""

from .semantic_mapping import SEMANTIC_MAPPING, lookup_semantic, extract_mapping_terms
from .retrieval import MultiStageRetriever, AttractionQuery, multi_stage_search
from .evidence_builder import (
    FieldEvidence,
    AttractionEvidence,
    EvidenceSummary,
    EvidenceStatus,
    build_attraction_evidence,
    build_evidence_list,
    summarize_attraction,
)
from .claim_validator import (
    ClaimVerdict,
    Claim,
    ClaimValidationResult,
    validate_claims,
    summary as claim_summary,
)
from .groundedness_checker import (
    GroundednessResult,
    CriterionResult,
    GroundednessReport,
    GroundednessChecker,
)

__all__ = [
    "SEMANTIC_MAPPING",
    "lookup_semantic",
    "extract_mapping_terms",
    "MultiStageRetriever",
    "AttractionQuery",
    "multi_stage_search",
    "FieldEvidence",
    "AttractionEvidence",
    "EvidenceSummary",
    "EvidenceStatus",
    "build_attraction_evidence",
    "build_evidence_list",
    "summarize_attraction",
    "ClaimVerdict",
    "Claim",
    "ClaimValidationResult",
    "validate_claims",
    "claim_summary",
    "GroundednessResult",
    "CriterionResult",
    "GroundednessReport",
    "GroundednessChecker",
]

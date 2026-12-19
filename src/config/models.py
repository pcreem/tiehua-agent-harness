"""Centralized model configuration for the Taipei Tourism AI Agent.

All model references should use this module to ensure consistency and easy maintenance.

Test results (2026-12-19):
- WORKS: kilo-auto/small, nvidia/nemotron-3-ultra-550b-a55b:free
- RETURNS NONE: kilo-auto/free, nvidia/nemotron-3.5-super-vl:free, nvidia/nemotron-3.5-lightning:free, liquid/lfm-3-1.7b:free, recursive/flint-v1.1:free
- REQUIRES CREDITS (402): kilo-auto/balanced, kilo-auto/frontier, kilo-auto/frontier, kilo-auto/efficient
- ERROR (400): scaledown/toolcall:free, scaledown/toolcall-fast:free
- REQUIRES CREDITS (402): openrouter/auto
"""

# Primary model (currently working well)
DEFAULT_MODEL = "kilo-auto/small"

# Fallback chain - tried in order when primary fails
# Ordered by: reliability > speed > capability
MODEL_FALLBACK_CHAIN = [
    "kilo-auto/small",                    # Primary - stable, fast, free (WORKS)
    "nvidia/nemotron-3-ultra-550b-a55b:free",  # Fallback 1 - powerful, free (WORKS)
]

# Models that are known to NOT work (return None or require credits)
# Kept for reference but excluded from fallback chain
BROKEN_MODELS = {
    "nvidia/nemotron-3.5-super-vl:free": "returns None content",
    "kilo-auto/balanced": "requires credits (402 error)",
    "kilo-auto/frontier": "requires credits (402 error)",
    "kilo-auto/efficient": "requires credits (402 error)",
    "kilo-auto/free": "returns None content",
    "nvidia/nemotron-3.5-super-vl:free": "returns None content",
    "nvidia/nemotron-3.5-lightning:free": "returns None content",
    "liquid/lfm-3-1.7b:free": "returns None content",
    "recursive/flint-v1.1:free": "returns None content",
    "scaledown/toolcall:free": "error 400: requires tool calls",
    "scaledown/toolcall-fast:free": "error 400: requires tool calls",
    "openrouter/auto": "requires credits (402 error)",
}

# All available free models (for reference)
ALL_FREE_MODELS = [
    "kilo-auto/small",
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    "nvidia/nemotron-3-super-120b-a12b:free",
    "nvidia/nemotron-3-nano-30b-a3b",
    "nvidia/nemotron-nano-12b-v2-vl",
    "nvidia/nemotron-nano-9b-v2",
    "kilo-auto/free",
    "kilo-auto/balanced",
    "kilo-auto/frontier",
    "kilo-auto/efficient",
]

# Working models (tested and confirmed)
WORKING_MODELS = [
    "kilo-auto/small",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
]

# Model priority for different use cases
MODEL_PRIORITY = {
    "agent": MODEL_FALLBACK_CHAIN,
    "intent_classifier": ["kilo-auto/small"],
    "geo_extractor": ["kilo-auto/small"],
    "safety_judge": ["kilo-auto/small"],
    "evaluation_judge": MODEL_FALLBACK_CHAIN,
    "synthesis": MODEL_FALLBACK_CHAIN,
}


def get_model_for_use_case(use_case: str) -> str:
    """Get the primary model for a specific use case."""
    return MODEL_PRIORITY.get(use_case, [DEFAULT_MODEL])[0]


def get_fallback_chain(use_case: str = None) -> list:
    """Get the fallback chain for a use case."""
    if use_case and use_case in MODEL_PRIORITY:
        return MODEL_PRIORITY[use_case]
    return MODEL_FALLBACK_CHAIN


def is_model_broken(model: str) -> bool:
    """Check if a model is known to be broken."""
    return model in BROKEN_MODELS


def get_all_working_models() -> list:
    """Get all models that are known to work (primary + fallbacks)."""
    return WORKING_MODELS


def get_all_free_models() -> list:
    """Get all available free models."""
    return ALL_FREE_MODELS
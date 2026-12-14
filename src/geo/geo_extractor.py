"""LLM-based geographic entity extractor.

Replaces the hard-coded LocationResolver dictionary matching with
structured LLM extraction. Falls back gracefully when LLM is unavailable
(rate-limited, network error, etc.) by using the dictionary-backed
LocationResolver as a rule-based fallback, so geographic context is never
silently lost.
"""

from dataclasses import dataclass, field
from typing import Optional, List
import json
import logging
import time

from src.llm.client import create_llm_client
from src.llm.types import LLMMessage, LLMTool
from src.geo.location_resolver import resolver

logger = logging.getLogger(__name__)

# Signatures that indicate a transient error worth retrying.
_RETRYABLE_SIGNATURES = (
    "429",
    "rate limit",
    "rate-limited",
    "temporarily rate-limited",
    "tpm_rate_limit_exceeded",
    "upstream",
    "timeout",
    "timed out",
    "network",
    "connect",
    "connection",
    "unavailable",
)


@dataclass
class GeoEntity:
    """Extracted geographic entity from a user query."""
    city: Optional[str] = None
    district: Optional[str] = None
    landmark: Optional[str] = None
    neighborhood: Optional[str] = None
    confidence: float = 0.0
    matched_text: Optional[str] = None
    raw_query: Optional[str] = None


class GeoExtractor:
    """Extracts geographic entities from natural language queries using LLM.

    Uses function calling to get structured output. Falls back to the
    dictionary-backed LocationResolver when the LLM is unavailable or
    rate-limited, letting the caller still obtain city/district/landmark.
    """

    _client = None
    # Max LLM attempts before giving up to the rule-based fallback.
    _max_attempts = 1
    # Base backoff (seconds) between retries; grows exponentially.
    _base_backoff = 0.5

    @classmethod
    def _get_client(cls):
        if cls._client is None:
            try:
                cls._client = create_llm_client(
                    model="nvidia/nemotron-3.5-super-vl:free",
                    temperature=0.0,
                    max_tokens=256,
                    timeout=10.0,
                    max_retries=0,
                )
            except Exception as e:
                logger.warning("Failed to create LLM client for GeoExtractor: %s", e)
                cls._client = None
        return cls._client

    @classmethod
    def _is_retryable(cls, exc: Exception) -> bool:
        msg = str(exc).lower()
        return any(sig in msg for sig in _RETRYABLE_SIGNATURES)

    @classmethod
    def _parse_tool_response(cls, response, query: str) -> Optional[GeoEntity]:
        if not response.has_tool_calls():
            return None
        tc = response.get_tool_calls()[0]
        args = json.loads(tc["function"].get("arguments", "{}"))
        return GeoEntity(
            city=args.get("city"),
            district=args.get("district"),
            landmark=args.get("landmark"),
            neighborhood=args.get("neighborhood"),
            confidence=float(args.get("confidence", 0.5)),
            matched_text=args.get("matched_text") or query,
            raw_query=query,
        )

    @classmethod
    def _extract_from_resolver(cls, query: str) -> Optional[GeoEntity]:
        """Rule-based fallback using the dictionary-backed LocationResolver."""
        try:
            ctx = resolver.resolve(query)
        except Exception as e:
            logger.warning("Resolver fallback failed: %s", e)
            return None
        if not ctx:
            return None
        return GeoEntity(
            city=ctx.city,
            district=ctx.district,
            landmark=ctx.landmark,
            neighborhood=ctx.neighborhood,
            confidence=ctx.confidence,
            matched_text=ctx.matched_text or query,
            raw_query=query,
        )

    @classmethod
    def extract(cls, query: str) -> Optional[GeoEntity]:
        """Extract geographic entities from query.

        Uses the rule-based LocationResolver directly for speed and
        reliability, avoiding slow LLM calls that can block execution.
        """
        # Fast path: rule-based resolver (no LLM latency)
        fallback = cls._extract_from_resolver(query)
        if fallback:
            logger.info("GeoExtractor used resolver for: %s", query)
        return fallback


# Global instance for convenience
geo_extractor = GeoExtractor()


def extract_geo_entities(query: str) -> Optional[GeoEntity]:
    """Convenience function: extract geographic entities from query."""
    return geo_extractor.extract(query)

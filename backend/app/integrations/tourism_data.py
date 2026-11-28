"""Tourism data integration.

Loads the standardized, processed attraction dataset produced by the import
pipeline (data/processed/). Formal queries should use the standardized data,
never re-download the raw dataset on every request.
"""

import json
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger("integrations.tourism_data")

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
PROCESSED_PATH = BASE_DIR / "data" / "processed" / "attractions.json"


def load_processed_attractions() -> list[dict[str, Any]]:
    """Return the standardized attraction records as a list of dicts."""
    if not PROCESSED_PATH.exists():
        logger.warning("processed_attractions_missing", path=str(PROCESSED_PATH))
        return []
    with open(PROCESSED_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("attractions", [])

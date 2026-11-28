"""Integrations package."""

from app.integrations.base import (
    IntegrationError,
    IntegrationInvalidResponseError,
    IntegrationTimeoutError,
    IntegrationUnavailableError,
)
from app.integrations.open_meteo import OpenMeteoClient
from app.integrations.osrm import OsrmClient
from app.integrations.tourism_data import load_processed_attractions

__all__ = [
    "IntegrationError",
    "IntegrationTimeoutError",
    "IntegrationUnavailableError",
    "IntegrationInvalidResponseError",
    "OpenMeteoClient",
    "OsrmClient",
    "load_processed_attractions",
]

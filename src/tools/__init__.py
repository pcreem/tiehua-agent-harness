"""Tools module for Agent Harness."""

from .base import (
    BaseTool,
    ToolResult,
    ToolError,
    ToolSchema,
    ToolRegistry,
    get_tool_registry,
    register_tool,
)
from .weather import WeatherTool, WeatherInput, WeatherOutput, get_weather
from .attractions import (
    AttractionsTool,
    AttractionSearchInput,
    AttractionSearchOutput,
    search_attractions,
    NearbyAttractionTool,
    NearbyAttractionInput,
    NearbyAttractionOutput,
    search_nearby_attractions,
    RandomAttractionTool,
    RandomAttractionInput,
    RandomAttractionOutput,
    get_random_attraction,
    AttractionComparisonTool,
    AttractionComparisonInput,
    AttractionComparisonOutput,
    compare_attractions,
)
from .hotel import HotelSearchTool, HotelSearchInput, HotelSearchOutput, search_hotels
from .restaurant import RestaurantSearchTool, RestaurantSearchInput, RestaurantSearchOutput, search_restaurants
from .event import EventSearchTool, EventSearchInput, EventSearchOutput, search_events
from .transport import TransportTool, TransportInput, TransportOutput, get_transport_info
from .knowledge import KnowledgeSearchTool, KnowledgeSearchInput, KnowledgeSearchOutput, search_knowledge


def register_default_tools() -> ToolRegistry:
    """Register built-in tools into the global registry.

    Idempotent: safe to call multiple times.
    """
    registry = get_tool_registry()
    defaults = [WeatherTool(), AttractionsTool(), NearbyAttractionTool(), RandomAttractionTool(), AttractionComparisonTool(), TransportTool(), KnowledgeSearchTool(), HotelSearchTool(), RestaurantSearchTool(), EventSearchTool()]
    for tool in defaults:
        if tool.name not in registry._tools:
            registry.register(tool)
    return registry


register_default_tools()


__all__ = [
    "BaseTool",
    "ToolResult",
    "ToolError",
    "ToolSchema",
    "ToolRegistry",
    "get_tool_registry",
    "register_tool",
    "register_default_tools",
    "WeatherTool",
    "WeatherInput",
    "WeatherOutput",
    "get_weather",
    "AttractionsTool",
    "AttractionSearchInput",
    "AttractionSearchOutput",
    "search_attractions",
    "NearbyAttractionTool",
    "NearbyAttractionInput",
    "NearbyAttractionOutput",
    "search_nearby_attractions",
    "RandomAttractionTool",
    "RandomAttractionInput",
    "RandomAttractionOutput",
    "get_random_attraction",
    "AttractionComparisonTool",
    "AttractionComparisonInput",
    "AttractionComparisonOutput",
    "compare_attractions",
    "TransportTool",
    "TransportInput",
    "TransportOutput",
    "get_transport_info",
    "KnowledgeSearchTool",
    "KnowledgeSearchInput",
    "KnowledgeSearchOutput",
    "search_knowledge",
    "HotelSearchTool",
    "HotelSearchInput",
    "HotelSearchOutput",
    "search_hotels",
    "RestaurantSearchTool",
    "RestaurantSearchInput",
    "RestaurantSearchOutput",
    "search_restaurants",
    "EventSearchTool",
    "EventSearchInput",
    "EventSearchOutput",
    "search_events",
]
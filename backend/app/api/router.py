"""API router - mounts all v1 sub-routers under /api/v1."""

from fastapi import APIRouter

from app.api.v1 import (
    agent,
    attractions,
    chat,
    conversation,
    favorite,
    health,
    itinerary,
    transport,
    weather,
)

api_router = APIRouter()

api_router.include_router(health.router, prefix="/health", tags=["Health"])
api_router.include_router(chat.router, prefix="/chat", tags=["Chat"])
api_router.include_router(attractions.router, prefix="/attractions", tags=["Attractions"])
api_router.include_router(weather.router, prefix="/weather", tags=["Weather"])
api_router.include_router(transport.router, prefix="/transport", tags=["Transport"])
api_router.include_router(conversation.router, prefix="/conversations", tags=["Conversations"])
api_router.include_router(favorite.router, prefix="/favorites", tags=["Favorites"])
api_router.include_router(itinerary.router, prefix="/itineraries", tags=["Itineraries"])
api_router.include_router(agent.router, prefix="/agent", tags=["Agent"])

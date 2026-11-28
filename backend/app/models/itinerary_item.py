"""Itinerary item model."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class ItineraryItem(Base):
    """A single attraction stop within an itinerary."""

    __tablename__ = "itinerary_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    itinerary_id: Mapped[str] = mapped_column(String(32), ForeignKey("itineraries.id", ondelete="CASCADE"), nullable=False)
    attraction_id: Mapped[str] = mapped_column(String(128), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    itinerary = relationship("Itinerary", back_populates="items")

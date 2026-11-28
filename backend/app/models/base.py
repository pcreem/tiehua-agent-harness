"""Shared base and mixins for SQLAlchemy models."""

import uuid
from datetime import datetime
from typing import Annotated

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column


def _generate_id() -> str:
    return uuid.uuid4().hex


# Reusable annotated primary key
Id = Annotated[str, mapped_column(String(32), primary_key=True, default=_generate_id)]
CreatedAt = Annotated[
    datetime,
    mapped_column(DateTime, default=datetime.utcnow, nullable=False),
]
UpdatedAt = Annotated[
    datetime,
    mapped_column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    ),
]


class TimestampMixin:
    """Adds created_at / updated_at columns."""

    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

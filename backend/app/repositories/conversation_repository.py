"""Conversation repository."""

from datetime import datetime

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.models.conversation import Conversation
from app.models.message import Message
from app.repositories.base import BaseRepository


class ConversationRepository(BaseRepository[Conversation]):
    def __init__(self, db: Session):
        super().__init__(Conversation, db)

    def list_by_session(self, session_id: str, *, limit: int = 50, offset: int = 0) -> list[Conversation]:
        return (
            self.db.query(Conversation)
            .filter(Conversation.session_id == session_id)
            .order_by(desc(Conversation.updated_at))
            .offset(offset)
            .limit(limit)
            .all()
        )

    def get_with_messages(self, conversation_id: str) -> Conversation | None:
        return self.db.get(Conversation, conversation_id)

    def list_messages(
        self, conversation_id: str, *, limit: int = 100, offset: int = 0
    ) -> list[Message]:
        return (
            self.db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
            .offset(offset)
            .limit(limit)
            .all()
        )

    def add_message(self, conversation_id: str, role: str, content: str) -> Message:
        now = datetime.utcnow()
        message = Message(conversation_id=conversation_id, role=role, content=content, created_at=now)
        self.db.add(message)
        conv = self.db.get(Conversation, conversation_id)
        if conv is not None:
            conv.updated_at = now
        self.db.commit()
        self.db.refresh(message)
        return message

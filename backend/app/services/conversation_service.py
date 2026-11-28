"""Conversation service."""

import uuid

from app.repositories.conversation_repository import ConversationRepository
from app.schemas.chat import (
    ConversationCreate,
    ConversationDetailResponse,
    ConversationResponse,
    MessageResponse,
)


class ConversationService:
    def __init__(self, repo: ConversationRepository):
        self.repo = repo

    def ensure_session(self, db, session_id: str | None = str) -> str:
        from app.models.session import Session
        if not session_id:
            session = Session()
            db.add(session)
            db.commit()
            db.refresh(session)
            return session.id
        return session_id

    def create(self, db, data: ConversationCreate) -> ConversationResponse:
        session_id = data.session_id or str(uuid.uuid4())
        from app.models.session import Session
        session = db.get(Session, session_id)
        if session is None:
            session = Session(id=session_id)
            db.add(session)
            db.commit()
        conv = __import__("app.models.conversation", fromlist=["Conversation"]).Conversation(
            session_id=session_id, title=data.title or "新對話"
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        return ConversationResponse.model_validate(conv)

    def get(self, db, conversation_id: str) -> ConversationResponse | None:
        conv = self.repo.get(conversation_id)
        if not conv:
            return None
        return ConversationResponse.model_validate(conv)

    def list(self, db, session_id: str) -> list[ConversationResponse]:
        convs = self.repo.list_by_session(session_id)
        return [ConversationResponse.model_validate(c) for c in convs]

    def detail(self, db, conversation_id: str) -> ConversationDetailResponse | None:
        conv = self.repo.get_with_messages(conversation_id)
        if not conv:
            return None
        messages = self.repo.list_messages(conversation_id)
        return ConversationDetailResponse.model_validate({
            **conv.__dict__,
            "messages": [MessageResponse.model_validate(m) for m in messages],
        })

    def add_message(self, db, conversation_id: str, role: str, content: str) -> MessageResponse:
        msg = self.repo.add_message(conversation_id, role, content)
        return MessageResponse.model_validate(msg)

    def delete(self, db, conversation_id: str) -> bool:
        return self.repo.delete(conversation_id)

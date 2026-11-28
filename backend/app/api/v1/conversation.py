"""Conversation API v1 (spec 12.1 B)."""


from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import get_db
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.chat import ConversationCreate, ConversationDetailResponse, ConversationResponse
from app.services.conversation_service import ConversationService

router = APIRouter()


@router.post("", response_model=ConversationResponse)
def create_conversation(data: ConversationCreate, db: Session = Depends(get_db)):
    svc = ConversationService(ConversationRepository(db))
    return svc.create(db, data)


@router.get("", response_model=list[ConversationResponse])
def list_conversations(session_id: str | None = None, db: Session = Depends(get_db)):
    svc = ConversationService(ConversationRepository(db))
    return svc.list(db, session_id or "")


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(conversation_id: str, db: Session = Depends(get_db)):
    svc = ConversationService(ConversationRepository(db))
    conv = svc.detail(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="對話不存在")
    return conv


@router.delete("/{conversation_id}")
def delete_conversation(conversation_id: str, db: Session = Depends(get_db)):
    svc = ConversationService(ConversationRepository(db))
    ok = svc.delete(db, conversation_id)
    if not ok:
        raise HTTPException(status_code=404, detail="對話不存在")
    return {"ok": True}

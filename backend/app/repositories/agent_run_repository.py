"""Agent run repository."""

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.models.agent_run import AgentRun
from app.repositories.base import BaseRepository


class AgentRunRepository(BaseRepository[AgentRun]):
    def __init__(self, db: Session):
        super().__init__(AgentRun, db)

    def list_by_conversation(
        self, conversation_id: str, *, limit: int = 50, offset: int = 0
    ) -> list[AgentRun]:
        return (
            self.db.query(AgentRun)
            .filter(AgentRun.conversation_id == conversation_id)
            .order_by(desc(AgentRun.created_at))
            .offset(offset)
            .limit(limit)
            .all()
        )

    def list_all(self, *, limit: int = 50, offset: int = 0) -> list[AgentRun]:
        return (
            self.db.query(AgentRun)
            .order_by(desc(AgentRun.created_at))
            .offset(offset)
            .limit(limit)
            .all()
        )

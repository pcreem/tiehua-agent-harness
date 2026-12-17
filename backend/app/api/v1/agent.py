"""Agent Lab API v1 - runs, traces, metrics (spec 12.1 H)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import get_db
from app.repositories.agent_run_repository import AgentRunRepository
from app.schemas.agent import (
    AgentMetricsResponse,
    AgentRunListResponse,
    AgentRunResponse,
    AgentTestRunRequest,
    AgentTestRunResponse,
    EvaluationResponse,
    ToolExecutionResponse,
    TraceEventResponse,
)
from app.services.agent_service import AgentService

router = APIRouter()


@router.get("/runs", response_model=AgentRunListResponse)
def list_agent_runs(limit: int = 50, offset: int = 0, db: Session = Depends(get_db)):
    svc = AgentService(AgentRunRepository(db))
    return svc.list_runs(db, limit=limit, offset=offset)


@router.get("/runs/{run_id}", response_model=AgentRunResponse)
def get_agent_run(run_id: str, db: Session = Depends(get_db)):
    svc = AgentService(AgentRunRepository(db))
    run = svc.get(db, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="執行紀錄不存在")
    return run


@router.get("/runs/{run_id}/traces", response_model=list[TraceEventResponse])
def get_agent_run_traces(run_id: str, db: Session = Depends(get_db)):
    svc = AgentService(AgentRunRepository(db))
    run = svc.repo.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="執行紀錄不存在")
    return svc.get_traces(db, run_id)


@router.get("/runs/{run_id}/tools", response_model=list[ToolExecutionResponse])
def get_agent_run_tools(run_id: str, db: Session = Depends(get_db)):
    svc = AgentService(AgentRunRepository(db))
    run = svc.repo.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="執行紀錄不存在")
    return svc.get_tools(db, run_id)


@router.get("/runs/{run_id}/evaluation", response_model=EvaluationResponse | None)
def get_agent_run_evaluation(run_id: str, db: Session = Depends(get_db)):
    svc = AgentService(AgentRunRepository(db))
    run = svc.repo.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="執行紀錄不存在")
    return svc.get_evaluation(db, run_id)


@router.post("/runs/{run_id}/retries", response_model=AgentTestRunResponse)
def retry_agent_run(run_id: str, db: Session = Depends(get_db)):
    svc = AgentService(AgentRunRepository(db))
    run = svc.repo.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="執行紀錄不存在")
    result = svc.retry_run(db, run_id)
    if not result:
        raise HTTPException(status_code=500, detail="重試執行失敗")
    return result


@router.post("/test-runs", response_model=AgentTestRunResponse)
def run_agent_test(req: AgentTestRunRequest, db: Session = Depends(get_db)):
    svc = AgentService(AgentRunRepository(db))
    return svc.run_test(db, req.query, req.language)


@router.get("/metrics", response_model=AgentMetricsResponse)
def get_agent_metrics(db: Session = Depends(get_db)):
    svc = AgentService(AgentRunRepository(db))
    return svc.metrics(db)

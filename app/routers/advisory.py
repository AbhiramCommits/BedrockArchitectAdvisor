import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from app.deps import BedrockClientDep, DbSession, PricingServiceDep, SettingsDep
from app.models.advisory import AdvisoryRun, ArchitectureProposal
from app.schemas.advisory import (
    AdvisoryCreateRequest,
    AdvisoryResultResponse,
    AdvisoryRunListItem,
    AdvisoryRunListResponse,
    Audience,
)
from app.services.advisory import AdvisoryService, result_from_rows

router = APIRouter(prefix="/api/v1", tags=["advisory"])


@router.post("/advisory", response_model=AdvisoryResultResponse, status_code=201)
async def create_advisory(
    payload: AdvisoryCreateRequest,
    db: DbSession,
    settings: SettingsDep,
    client: BedrockClientDep,
    pricing: PricingServiceDep,
) -> AdvisoryResultResponse:
    service = AdvisoryService(client=client, pricing=pricing, settings=settings)
    return await run_in_threadpool(service.run, db, payload.description, payload.budget_usd)


@router.get("/advisory/{run_id}", response_model=AdvisoryResultResponse)
async def get_advisory(run_id: uuid.UUID, db: DbSession) -> AdvisoryResultResponse:
    run = db.get(AdvisoryRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="advisory run not found")
    proposal = db.scalars(
        select(ArchitectureProposal).where(ArchitectureProposal.run_id == run_id)
    ).first()
    if proposal is None:
        raise HTTPException(status_code=404, detail="architecture proposal not found for run")
    return result_from_rows(run, proposal)


@router.get("/advisory/{run_id}/summary")
async def get_advisory_summary(
    run_id: uuid.UUID,
    audience: Annotated[Audience, Query(...)],
    db: DbSession,
) -> Response:
    run = db.get(AdvisoryRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="advisory run not found")
    proposal = db.scalars(
        select(ArchitectureProposal).where(ArchitectureProposal.run_id == run_id)
    ).first()
    if proposal is None:
        raise HTTPException(status_code=404, detail="architecture proposal not found for run")
    content = (
        proposal.executive_summary if audience is Audience.EXECUTIVE else proposal.technical_writeup
    )
    return Response(content=content, media_type="text/markdown")


@router.get("/runs", response_model=AdvisoryRunListResponse)
async def list_runs(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdvisoryRunListResponse:
    total = db.scalar(select(func.count()).select_from(AdvisoryRun)) or 0
    runs = db.scalars(
        select(AdvisoryRun).order_by(AdvisoryRun.created_at.desc()).limit(limit).offset(offset)
    ).all()
    items = [
        AdvisoryRunListItem(
            id=run.id,
            created_at=run.created_at,
            status=run.status,
            model_id=run.model_id,
            latency_ms=run.latency_ms,
            description_preview=run.raw_workload_description[:200],
        )
        for run in runs
    ]
    return AdvisoryRunListResponse(items=items, total=total, limit=limit, offset=offset)

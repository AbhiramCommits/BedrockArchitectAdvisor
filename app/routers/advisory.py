from fastapi import APIRouter, HTTPException

from app.schemas.advisory import AdvisoryRequest, AdvisoryRunRead

router = APIRouter(prefix="/advisories", tags=["advisories"])


@router.post("", response_model=AdvisoryRunRead, status_code=201)
async def create_advisory(payload: AdvisoryRequest) -> AdvisoryRunRead:
    raise HTTPException(status_code=501, detail="Advisory generation is not implemented yet")


@router.get("/{run_id}", response_model=AdvisoryRunRead)
async def get_advisory(run_id: str) -> AdvisoryRunRead:
    raise HTTPException(status_code=501, detail="Advisory retrieval is not implemented yet")

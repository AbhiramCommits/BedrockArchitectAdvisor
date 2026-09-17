from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from app.metrics import REGISTRY

router = APIRouter(tags=["ops"])


@router.get("/metrics")
async def metrics() -> PlainTextResponse:
    """Prometheus text exposition of advisory counters."""
    return PlainTextResponse(REGISTRY.render(), media_type="text/plain; version=0.0.4")

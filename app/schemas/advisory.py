import enum
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.advisory import RunStatus
from app.schemas.architecture import ProposedArchitecture
from app.schemas.pricing import CostEstimate
from app.schemas.requirements import WorkloadRequirements


class AdvisoryCreateRequest(BaseModel):
    description: str = Field(min_length=10, max_length=20000)
    budget_usd: float | None = Field(default=None, ge=0)


class BudgetStatus(enum.StrEnum):
    OVER = "over"
    UNDER = "under"


class Audience(enum.StrEnum):
    EXECUTIVE = "executive"
    TECHNICAL = "technical"


class AdvisoryResultResponse(BaseModel):
    run_id: uuid.UUID
    created_at: datetime
    status: RunStatus
    model_id: str | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    requirements: WorkloadRequirements
    architecture: ProposedArchitecture
    cost_estimate: CostEstimate
    technical_writeup: str
    executive_summary: str
    budget_status: BudgetStatus | None = None
    cost_reduction_suggestions: list[str] = Field(default_factory=list)


class AdvisoryRunListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    status: RunStatus
    model_id: str | None
    latency_ms: int | None
    description_preview: str


class AdvisoryRunListResponse(BaseModel):
    items: list[AdvisoryRunListItem]
    total: int
    limit: int
    offset: int

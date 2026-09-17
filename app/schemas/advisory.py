import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.advisory import RunStatus


class AdvisoryRequest(BaseModel):
    raw_workload_description: str = Field(min_length=10, max_length=20000)


class ArchitectureProposalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    requirements_json: dict[str, Any]
    architecture_json: dict[str, Any]
    cost_estimate_json: dict[str, Any]
    technical_writeup: str
    executive_summary: str


class AdvisoryRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    raw_workload_description: str
    status: RunStatus
    model_id: str | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None


class AdvisoryRunWithProposals(AdvisoryRunRead):
    proposals: list[ArchitectureProposalRead] = []

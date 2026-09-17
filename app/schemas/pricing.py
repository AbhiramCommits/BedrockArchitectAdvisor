import enum

from pydantic import BaseModel, Field


class CostConfidence(enum.StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ComponentCostLineItem(BaseModel):
    aws_service: str
    monthly_cost_usd: float | None
    currency: str | None
    warnings: list[str] = Field(default_factory=list)


class CostEstimate(BaseModel):
    line_items: list[ComponentCostLineItem]
    total_monthly_usd: float | None
    currency: str | None
    confidence: CostConfidence
    unpriced_components: list[str] = Field(default_factory=list)

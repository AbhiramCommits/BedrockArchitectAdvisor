import enum

from pydantic import BaseModel, Field, model_validator


class Pillar(enum.StrEnum):
    OPERATIONAL_EXCELLENCE = "operational_excellence"
    SECURITY = "security"
    RELIABILITY = "reliability"
    PERFORMANCE_EFFICIENCY = "performance_efficiency"
    COST_OPTIMIZATION = "cost_optimization"
    SUSTAINABILITY = "sustainability"


class ArchitectureComponent(BaseModel):
    aws_service: str = Field(description='The AWS service used, e.g. "Amazon ECS Fargate".')
    role_in_architecture: str = Field(description="What this component does for the workload.")
    justification: str = Field(
        description="Why this service was chosen over the rejected alternatives."
    )
    pricing_dimensions: dict[str, float] = Field(
        description=(
            'The quantity knobs needed for costing, e.g. {"vcpu_hours": 720, "gb_hours": 1440}.'
        )
    )
    rejected_alternatives: list[str] = Field(
        description="Alternative AWS services considered and why they were rejected."
    )


class PillarAssessment(BaseModel):
    how_addressed: str = Field(description="How the proposed architecture addresses this pillar.")
    tradeoff_accepted: str = Field(
        description="The explicit tradeoff accepted for this pillar; never 'N/A'."
    )
    risk_if_ignored: str = Field(description="What breaks or degrades if this pillar is neglected.")


class ProposedArchitecture(BaseModel):
    """Proposed AWS reference architecture with Well-Architected pillar assessments."""

    summary: str = Field(description="Two to four sentences describing the overall architecture.")
    components: list[ArchitectureComponent] = Field(min_length=1)
    wellarchitected: dict[Pillar, PillarAssessment] = Field(
        description="Exactly one assessment per Well-Architected pillar (six total)."
    )

    @model_validator(mode="after")
    def _all_pillars_present(self) -> "ProposedArchitecture":
        missing = [pillar.value for pillar in Pillar if pillar not in self.wellarchitected]
        if missing:
            raise ValueError(f"missing Well-Architected pillar assessment(s): {', '.join(missing)}")
        return self

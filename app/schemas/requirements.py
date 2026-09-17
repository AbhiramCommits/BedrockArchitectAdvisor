import enum

from pydantic import BaseModel, Field


class WorkloadType(enum.StrEnum):
    WEB_APP = "web_app"
    BATCH_ETL = "batch_etl"
    STREAMING = "streaming"
    ML_INFERENCE = "ml_inference"
    STATIC_SITE = "static_site"
    INTERNAL_API = "internal_api"


class DataSensitivity(enum.StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    PII = "pii"
    PHI = "phi"
    PCI = "pci"


class AvailabilityTarget(enum.StrEnum):
    SINGLE_AZ = "single_az"
    MULTI_AZ = "multi_az"
    MULTI_REGION = "multi_region"


class WorkloadRequirements(BaseModel):
    """Structured workload requirements extracted from a plain-language description."""

    workload_name: str = Field(description="Short descriptive name for the workload.")
    workload_type: WorkloadType = Field(description="The category of workload being described.")
    peak_requests_per_second: float = Field(
        ge=0, description="Expected peak requests per second at the busiest moment."
    )
    monthly_data_volume_gb: float = Field(
        ge=0, description="Approximate data volume ingested/processed/stored per month, in GB."
    )
    data_sensitivity: DataSensitivity = Field(
        description="Highest classification of the data the workload handles."
    )
    compliance_frameworks: list[str] = Field(
        description="Compliance frameworks that apply, e.g. SOC 2, HIPAA, PCI DSS. Empty if none."
    )
    availability_target: AvailabilityTarget = Field(
        description="Highest availability posture the customer implied."
    )
    monthly_budget_usd: float | None = Field(
        default=None, ge=0, description="Monthly spend cap in USD if the customer stated one."
    )
    stateful: bool = Field(
        description="Whether the workload keeps state (sessions, DBs, caches) that must survive "
        "restarts."
    )
    latency_sensitivity_ms: int | None = Field(
        default=None,
        ge=0,
        description="Maximum acceptable end-to-end latency in milliseconds, if the customer "
        "implied one.",
    )
    assumptions_made: list[str] = Field(
        description="Every assumption the model had to make because the customer did not "
        "specify it."
    )

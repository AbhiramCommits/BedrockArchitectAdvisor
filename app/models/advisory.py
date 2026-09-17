import enum
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Enum, ForeignKey, Integer, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

JSONVariant = JSON().with_variant(JSONB, "postgresql")


class RunStatus(enum.StrEnum):
    PENDING = "pending"
    COMPLETE = "complete"
    FAILED = "failed"


class AdvisoryRun(Base):
    __tablename__ = "advisory_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    raw_workload_description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[RunStatus] = mapped_column(
        Enum(RunStatus, name="run_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=RunStatus.PENDING,
    )
    model_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)

    proposals: Mapped[list["ArchitectureProposal"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class ArchitectureProposal(Base):
    __tablename__ = "architecture_proposals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("advisory_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requirements_json: Mapped[dict] = mapped_column(JSONVariant, nullable=False)
    architecture_json: Mapped[dict] = mapped_column(JSONVariant, nullable=False)
    cost_estimate_json: Mapped[dict] = mapped_column(JSONVariant, nullable=False)
    technical_writeup: Mapped[str] = mapped_column(Text, nullable=False)
    executive_summary: Mapped[str] = mapped_column(Text, nullable=False)

    run: Mapped[AdvisoryRun] = relationship(back_populates="proposals")

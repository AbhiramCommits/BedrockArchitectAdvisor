import logging

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.errors import AdvisorError
from app.metrics import REGISTRY
from app.middleware import get_request_id
from app.models.advisory import AdvisoryRun, ArchitectureProposal, RunStatus
from app.schemas.advisory import AdvisoryResultResponse, BudgetStatus
from app.schemas.architecture import Pillar, ProposedArchitecture
from app.schemas.pricing import CostEstimate
from app.schemas.requirements import WorkloadRequirements
from app.services.architect import propose_architecture
from app.services.bedrock_client import ConverseClient, MeteredConverseClient
from app.services.bedrock_cost import estimate_bedrock_cost
from app.services.extractor import extract_requirements
from app.services.narrator import render_executive_summary, render_technical_writeup
from app.services.pricing import PricingService

logger = logging.getLogger(__name__)


def assess_budget(
    reqs: WorkloadRequirements, cost: CostEstimate, arch: ProposedArchitecture
) -> tuple[BudgetStatus | None, list[str]]:
    """Compare the estimate to the budget and derive suggestions from cost-optimization."""
    budget = reqs.monthly_budget_usd
    if budget is None or cost.total_monthly_usd is None:
        return None, []
    if cost.total_monthly_usd <= budget:
        return BudgetStatus.UNDER, []
    assessment = arch.wellarchitected.get(Pillar.COST_OPTIMIZATION)
    suggestions = (
        [
            f"Apply the cost-optimization plan: {assessment.how_addressed}",
            f"Accept the documented tradeoff: {assessment.tradeoff_accepted}",
            f"Mitigate this risk: {assessment.risk_if_ignored}",
        ]
        if assessment is not None
        else []
    )
    return BudgetStatus.OVER, suggestions


class AdvisoryService:
    """Runs the extract -> propose -> cost -> narrate pipeline and persists the result."""

    def __init__(
        self,
        *,
        client: ConverseClient,
        pricing: PricingService,
        settings: Settings | None = None,
    ) -> None:
        self._client = client
        self._pricing = pricing
        self._settings = settings or get_settings()

    def run(
        self, db: Session, description: str, budget_usd: float | None
    ) -> AdvisoryResultResponse:
        metered = MeteredConverseClient(self._client)
        run = AdvisoryRun(
            raw_workload_description=description,
            status=RunStatus.PENDING,
            model_id=self._settings.bedrock_model_id,
        )
        db.add(run)
        db.commit()
        try:
            reqs = extract_requirements(description, client=metered)
            if budget_usd is not None:
                reqs = reqs.model_copy(update={"monthly_budget_usd": budget_usd})
            arch = propose_architecture(reqs, client=metered)
            cost = self._pricing.estimate_monthly_cost(arch)
            technical_writeup = render_technical_writeup(reqs, arch, cost)
            executive_summary = render_executive_summary(reqs, arch, cost, client=metered)
            budget_status, suggestions = assess_budget(reqs, cost, arch)
        except AdvisorError as exc:
            run.status = RunStatus.FAILED
            db.commit()
            REGISTRY.record_failure()
            logger.error(
                "advisory run failed",
                extra={
                    "request_id": get_request_id(),
                    "run_id": str(run.id),
                    "error": type(exc).__name__,
                    "detail": str(exc),
                },
            )
            raise
        run.status = RunStatus.COMPLETE
        run.latency_ms = round(metered.total_latency_ms)
        run.input_tokens = metered.total_input_tokens
        run.output_tokens = metered.total_output_tokens
        bedrock_cost_usd = estimate_bedrock_cost(
            self._settings.bedrock_model_id,
            run.input_tokens,
            run.output_tokens,
        )
        REGISTRY.record_run(
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            bedrock_cost_usd=bedrock_cost_usd,
        )
        logger.info(
            "advisory run completed",
            extra={
                "request_id": get_request_id(),
                "run_id": str(run.id),
                "model_id": run.model_id,
                "input_tokens": run.input_tokens,
                "output_tokens": run.output_tokens,
                "latency_ms": run.latency_ms,
                "bedrock_cost_usd": bedrock_cost_usd,
            },
        )
        db.add(
            ArchitectureProposal(
                run_id=run.id,
                requirements_json=reqs.model_dump(mode="json"),
                architecture_json=arch.model_dump(mode="json"),
                cost_estimate_json=cost.model_dump(mode="json"),
                technical_writeup=technical_writeup,
                executive_summary=executive_summary,
            )
        )
        db.commit()
        db.refresh(run)
        return AdvisoryResultResponse(
            run_id=run.id,
            created_at=run.created_at,
            status=run.status,
            model_id=run.model_id,
            latency_ms=run.latency_ms,
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            requirements=reqs,
            architecture=arch,
            cost_estimate=cost,
            technical_writeup=technical_writeup,
            executive_summary=executive_summary,
            budget_status=budget_status,
            cost_reduction_suggestions=suggestions,
        )


def result_from_rows(run: AdvisoryRun, proposal: ArchitectureProposal) -> AdvisoryResultResponse:
    reqs = WorkloadRequirements.model_validate(proposal.requirements_json)
    arch = ProposedArchitecture.model_validate(proposal.architecture_json)
    cost = CostEstimate.model_validate(proposal.cost_estimate_json)
    budget_status, suggestions = assess_budget(reqs, cost, arch)
    return AdvisoryResultResponse(
        run_id=run.id,
        created_at=run.created_at,
        status=run.status,
        model_id=run.model_id,
        latency_ms=run.latency_ms,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        requirements=reqs,
        architecture=arch,
        cost_estimate=cost,
        technical_writeup=proposal.technical_writeup,
        executive_summary=proposal.executive_summary,
        budget_status=budget_status,
        cost_reduction_suggestions=suggestions,
    )

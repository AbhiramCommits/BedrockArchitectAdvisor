from app.schemas.architecture import Pillar, ProposedArchitecture
from app.schemas.pricing import ComponentCostLineItem, CostConfidence, CostEstimate
from app.schemas.requirements import WorkloadRequirements
from app.services.advisory import assess_budget
from app.services.fake_bedrock import CANNED_ARCHITECTURE


def _reqs(budget: float | None) -> WorkloadRequirements:
    return WorkloadRequirements(
        workload_name="portal",
        workload_type="web_app",
        peak_requests_per_second=250.0,
        monthly_data_volume_gb=1200.0,
        data_sensitivity="internal",
        compliance_frameworks=[],
        availability_target="multi_az",
        monthly_budget_usd=budget,
        stateful=True,
        assumptions_made=[],
    )


def _cost(total: float | None) -> CostEstimate:
    return CostEstimate(
        line_items=[
            ComponentCostLineItem(
                aws_service="Amazon ECS Fargate",
                monthly_cost_usd=total,
                currency="USD",
            )
        ],
        total_monthly_usd=total,
        currency="USD",
        confidence=CostConfidence.HIGH,
        unpriced_components=[],
    )


def _arch() -> ProposedArchitecture:
    return ProposedArchitecture.model_validate(CANNED_ARCHITECTURE)


def test_over_budget_returns_over_with_cost_pillar_suggestions() -> None:
    status, suggestions = assess_budget(_reqs(10.0), _cost(242.75), _arch())
    assert status == "over"
    pillar = _arch().wellarchitected[Pillar.COST_OPTIMIZATION]
    assert suggestions == [
        f"Apply the cost-optimization plan: {pillar.how_addressed}",
        f"Accept the documented tradeoff: {pillar.tradeoff_accepted}",
        f"Mitigate this risk: {pillar.risk_if_ignored}",
    ]


def test_under_budget_returns_under_with_no_suggestions() -> None:
    status, suggestions = assess_budget(_reqs(1000.0), _cost(242.75), _arch())
    assert status == "under"
    assert suggestions == []


def test_exactly_at_budget_counts_as_under() -> None:
    status, _ = assess_budget(_reqs(242.75), _cost(242.75), _arch())
    assert status == "under"


def test_missing_budget_returns_none() -> None:
    assert assess_budget(_reqs(None), _cost(242.75), _arch()) == (None, [])


def test_missing_total_returns_none() -> None:
    assert assess_budget(_reqs(10.0), _cost(None), _arch()) == (None, [])

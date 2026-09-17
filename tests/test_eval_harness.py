from copy import deepcopy

from app.schemas.architecture import ArchitectureComponent, ProposedArchitecture
from app.schemas.pricing import ComponentCostLineItem, CostConfidence, CostEstimate
from app.schemas.requirements import WorkloadRequirements
from app.services.fake_bedrock import CANNED_ARCHITECTURE
from evals.scorer import (
    EvalCase,
    score_case,
    score_cost_sanity,
    score_extraction,
    score_pillar_completeness,
    score_service_coverage,
)


def _reqs(**overrides) -> WorkloadRequirements:
    base = {
        "workload_name": "portal",
        "workload_type": "web_app",
        "peak_requests_per_second": 250.0,
        "monthly_data_volume_gb": 1200.0,
        "data_sensitivity": "internal",
        "compliance_frameworks": ["SOC 2"],
        "availability_target": "multi_az",
        "monthly_budget_usd": None,
        "stateful": True,
        "latency_sensitivity_ms": 200,
        "assumptions_made": ["read-heavy traffic"],
    }
    base.update(overrides)
    return WorkloadRequirements.model_validate(base)


def _component(aws_service: str) -> ArchitectureComponent:
    return ArchitectureComponent(
        aws_service=aws_service,
        role_in_architecture="stores and serves content",
        justification="managed service keeps operational overhead low",
        pricing_dimensions={"gb_months": 1000.0},
        rejected_alternatives=[],
    )


def _arch(components: list[ArchitectureComponent] | None = None, wellarchitected=None):
    return ProposedArchitecture.model_validate(
        {
            "summary": "A simple reference design.",
            "components": components or [_component("Amazon S3")],
            "wellarchitected": wellarchitected or deepcopy(CANNED_ARCHITECTURE["wellarchitected"]),
        }
    )


def _cost(total: float) -> CostEstimate:
    return CostEstimate(
        line_items=[
            ComponentCostLineItem(aws_service="Amazon S3", monthly_cost_usd=total, currency="USD")
        ],
        total_monthly_usd=total,
        currency="USD",
        confidence=CostConfidence.HIGH,
        unpriced_components=[],
    )


def _case(**overrides) -> EvalCase:
    base = {
        "name": "test_case",
        "description": "A synthetic test case.",
        "expected_services": ["Amazon S3"],
        "forbidden_services": [],
        "expected_requirements": _reqs(),
        "reference_monthly_usd": 100.0,
        "max_monthly_usd": None,
    }
    base.update(overrides)
    return EvalCase(**base)


def test_perfect_run_scores_1_0() -> None:
    reqs = _reqs()
    result = score_case(_case(expected_requirements=reqs), reqs, _arch(), _cost(100.0))
    assert result.overall_score == 1.0
    assert all(value == 1.0 for value in result.scores.values())


def test_three_missing_pillars_halve_pillar_completeness() -> None:
    pillars = deepcopy(CANNED_ARCHITECTURE["wellarchitected"])
    for key in ["operational_excellence", "security", "reliability"]:
        pillars[key] = {
            "how_addressed": "ok",
            "tradeoff_accepted": "fine",
            "risk_if_ignored": "things break",
        }
    dimension = score_pillar_completeness(_arch(wellarchitected=pillars))
    assert dimension.score == 0.5
    assert dimension.details["passed"] == 3


def test_boilerplate_pillar_text_is_rejected() -> None:
    pillars = deepcopy(CANNED_ARCHITECTURE["wellarchitected"])
    pillars["security"] = {
        "how_addressed": "N/A",
        "tradeoff_accepted": "This pillar is covered elsewhere in the design.",
        "risk_if_ignored": "nothing",
    }
    dimension = score_pillar_completeness(_arch(wellarchitected=pillars))
    assert dimension.details["pillars"]["security"]["how_addressed"] is False
    assert dimension.score == round(5 / 6, 4)


def test_forbidden_service_hit_reduces_service_coverage() -> None:
    dimension = score_service_coverage(
        expected=["Amazon S3"],
        forbidden=["Amazon EC2"],
        actual=["Amazon S3", "Amazon EC2"],
    )
    assert dimension.score == 0.8
    assert dimension.details["forbidden_hits"] == ["amazon ec2"]
    assert dimension.details["recall"] == 1.0


def test_extraction_numeric_tolerance_boundary() -> None:
    at_tolerance = _reqs(peak_requests_per_second=312.5)
    beyond_tolerance = _reqs(peak_requests_per_second=313.0)
    expected = _reqs()
    assert score_extraction(expected, at_tolerance).score == 1.0
    assert score_extraction(expected, beyond_tolerance).score == round(10 / 11, 4)


def test_cost_sanity_ceiling_violation_is_zero() -> None:
    dimension = score_cost_sanity(_cost(120.0), reference=100.0, ceiling=100.0)
    assert dimension.score == 0.0
    assert dimension.details["within_ceiling"] is False


def test_cost_sanity_off_band_is_half() -> None:
    dimension = score_cost_sanity(_cost(400.0), reference=100.0, ceiling=None)
    assert dimension.score == 0.5


def test_cost_sanity_no_estimate_is_zero() -> None:
    dimension = score_cost_sanity(
        _cost(100.0).model_copy(update={"total_monthly_usd": None}), reference=100.0, ceiling=None
    )
    assert dimension.score == 0.0

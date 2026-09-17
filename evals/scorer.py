"""Scoring logic: measures generated outputs against hand-written reference cases."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.schemas.architecture import ProposedArchitecture
from app.schemas.pricing import CostEstimate
from app.schemas.requirements import WorkloadRequirements

SCORE_WEIGHTS: dict[str, float] = {
    "extraction_accuracy": 0.30,
    "service_coverage": 0.30,
    "pillar_completeness": 0.25,
    "cost_sanity": 0.15,
}

NUMERIC_TOLERANCE = 0.25
FORBIDDEN_SERVICE_PENALTY = 0.2
PILLAR_MIN_LENGTH = 20
PILLAR_STOPLIST = {
    "",
    "n/a",
    "na",
    "none",
    "not applicable",
    "not addressed",
    "tbd",
    "todo",
}
COST_RATIO_MIN = 0.3
COST_RATIO_MAX = 3.0


@dataclass(frozen=True)
class EvalCase:
    name: str
    description: str
    expected_services: list[str]
    forbidden_services: list[str]
    expected_requirements: WorkloadRequirements
    reference_monthly_usd: float | None
    max_monthly_usd: float | None

    @classmethod
    def from_yaml(cls, path: Path) -> "EvalCase":
        data = yaml.safe_load(path.read_text())
        if not isinstance(data, dict):
            raise ValueError(f"{path}: expected a YAML mapping")
        try:
            return cls(
                name=data.get("name") or path.stem,
                description=data["description"],
                expected_services=list(data["expected_services"]),
                forbidden_services=list(data.get("forbidden_services") or []),
                expected_requirements=WorkloadRequirements.model_validate(
                    data["expected_requirements"]
                ),
                reference_monthly_usd=data.get("reference_monthly_usd"),
                max_monthly_usd=data.get("max_monthly_usd"),
            )
        except KeyError as exc:
            raise ValueError(f"{path}: missing required key {exc}") from exc


@dataclass(frozen=True)
class DimensionScore:
    score: float
    details: dict[str, Any]


@dataclass(frozen=True)
class CaseScore:
    case_name: str
    scores: dict[str, float]
    overall_score: float
    details: dict[str, Any]


def _close_numeric(expected: float, actual: float) -> bool:
    return abs(actual - expected) <= NUMERIC_TOLERANCE * max(abs(expected), 1e-6)


def _optional_numeric(expected: float | None, actual: float | None) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    return _close_numeric(expected, actual)


def score_extraction(
    expected: WorkloadRequirements, actual: WorkloadRequirements
) -> DimensionScore:
    """Field-by-field match; numerics within +-25%, enums exact, lists as sets."""
    results: list[tuple[str, bool]] = [
        ("workload_name", expected.workload_name == actual.workload_name),
        ("workload_type", expected.workload_type is actual.workload_type),
        (
            "peak_requests_per_second",
            _close_numeric(expected.peak_requests_per_second, actual.peak_requests_per_second),
        ),
        (
            "monthly_data_volume_gb",
            _close_numeric(expected.monthly_data_volume_gb, actual.monthly_data_volume_gb),
        ),
        ("data_sensitivity", expected.data_sensitivity is actual.data_sensitivity),
        (
            "compliance_frameworks",
            set(expected.compliance_frameworks) == set(actual.compliance_frameworks),
        ),
        ("availability_target", expected.availability_target is actual.availability_target),
        (
            "monthly_budget_usd",
            _optional_numeric(expected.monthly_budget_usd, actual.monthly_budget_usd),
        ),
        ("stateful", expected.stateful == actual.stateful),
        (
            "latency_sensitivity_ms",
            _optional_numeric(expected.latency_sensitivity_ms, actual.latency_sensitivity_ms),
        ),
        (
            "assumptions_made",
            set(expected.assumptions_made) == set(actual.assumptions_made),
        ),
    ]
    passed = sum(ok for _, ok in results)
    return DimensionScore(
        score=round(passed / len(results), 4),
        details={
            "fields": [{"field": name, "passed": ok} for name, ok in results],
            "passed": passed,
            "total": len(results),
        },
    )


def score_service_coverage(
    expected: list[str], forbidden: list[str], actual: list[str]
) -> DimensionScore:
    """Recall of expected services minus a penalty per forbidden service hit."""
    expected_set = {s.strip().lower() for s in expected}
    forbidden_set = {s.strip().lower() for s in forbidden}
    actual_set = {s.strip().lower() for s in actual}
    matched = expected_set & actual_set
    hits = sorted(actual_set & forbidden_set)
    recall = len(matched) / len(expected_set) if expected_set else 1.0
    penalty = FORBIDDEN_SERVICE_PENALTY * len(hits)
    return DimensionScore(
        score=round(max(0.0, recall - penalty), 4),
        details={
            "matched": sorted(matched),
            "missed": sorted(expected_set - actual_set),
            "forbidden_hits": hits,
            "recall": round(recall, 4),
            "penalty": round(penalty, 4),
        },
    )


def _is_boilerplate(text: str) -> bool:
    stripped = text.strip()
    if len(stripped) < PILLAR_MIN_LENGTH:
        return True
    return stripped.lower().rstrip(".") in PILLAR_STOPLIST


def score_pillar_completeness(arch: ProposedArchitecture) -> DimensionScore:
    """Fraction of pillars with substantive how_addressed AND tradeoff_accepted."""
    results: dict[str, dict[str, bool]] = {}
    for pillar, assessment in arch.wellarchitected.items():
        how_ok = not _is_boilerplate(assessment.how_addressed)
        trade_ok = not _is_boilerplate(assessment.tradeoff_accepted)
        results[pillar.value] = {
            "how_addressed": how_ok,
            "tradeoff_accepted": trade_ok,
            "passed": how_ok and trade_ok,
        }
    passed = sum(1 for result in results.values() if result["passed"])
    return DimensionScore(
        score=round(passed / len(results), 4),
        details={"pillars": results, "passed": passed, "total": len(results)},
    )


def score_cost_sanity(
    cost: CostEstimate, reference: float | None, ceiling: float | None
) -> DimensionScore:
    """1.0 within ceiling and 0.3x-3x of reference; 0.5 off-band; 0.0 over ceiling."""
    total = cost.total_monthly_usd
    if total is None:
        return DimensionScore(
            score=0.0,
            details={"reason": "no total estimate produced"},
        )
    within_ceiling = ceiling is None or total <= ceiling
    within_band = (
        reference is None or reference * COST_RATIO_MIN <= total <= reference * COST_RATIO_MAX
    )
    if not within_ceiling:
        score = 0.0
    elif within_band:
        score = 1.0
    else:
        score = 0.5
    return DimensionScore(
        score=score,
        details={
            "total_monthly_usd": total,
            "reference_monthly_usd": reference,
            "max_monthly_usd": ceiling,
            "within_ceiling": within_ceiling,
            "within_band": within_band,
            "ratio_to_reference": round(total / reference, 3) if reference else None,
        },
    )


def score_case(
    case: EvalCase,
    requirements: WorkloadRequirements,
    architecture: ProposedArchitecture,
    cost_estimate: CostEstimate,
) -> CaseScore:
    dimensions = {
        "extraction_accuracy": score_extraction(case.expected_requirements, requirements),
        "service_coverage": score_service_coverage(
            case.expected_services,
            case.forbidden_services,
            [component.aws_service for component in architecture.components],
        ),
        "pillar_completeness": score_pillar_completeness(architecture),
        "cost_sanity": score_cost_sanity(
            cost_estimate, case.reference_monthly_usd, case.max_monthly_usd
        ),
    }
    overall = round(
        sum(SCORE_WEIGHTS[name] * dimension.score for name, dimension in dimensions.items()), 4
    )
    return CaseScore(
        case_name=case.name,
        scores={name: dimension.score for name, dimension in dimensions.items()},
        overall_score=overall,
        details={name: dimension.details for name, dimension in dimensions.items()},
    )

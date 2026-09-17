"""CLI eval harness.

Usage:
    python -m evals.run_eval --cases evals/reference_cases --out evals/results [--fake]
"""

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.schemas.architecture import ProposedArchitecture
from app.schemas.pricing import CostEstimate
from app.schemas.requirements import WorkloadRequirements
from app.services.architect import propose_architecture
from app.services.bedrock_client import ConverseClient, get_bedrock_client
from app.services.extractor import extract_requirements
from app.services.pricing import InMemoryPriceCacheStore, PricingService
from evals.offline_clients import make_offline_pipeline
from evals.scorer import SCORE_WEIGHTS, CaseScore, EvalCase, score_case


@dataclass(frozen=True)
class CaseRun:
    score: CaseScore
    requirements: WorkloadRequirements
    architecture: ProposedArchitecture
    cost_estimate: CostEstimate


@dataclass(frozen=True)
class EvalRunOutput:
    cases: list[CaseRun]
    aggregate: dict[str, float]
    worst_case: str


def _real_pipeline() -> tuple[ConverseClient, PricingService]:
    settings = get_settings()
    return (
        get_bedrock_client(settings),
        PricingService(
            store=InMemoryPriceCacheStore(), ttl_seconds=settings.pricing_cache_ttl_seconds
        ),
    )


def run_evals(cases_dir: Path, *, fake: bool) -> EvalRunOutput:
    paths = sorted(cases_dir.glob("*.yaml")) + sorted(cases_dir.glob("*.yml"))
    if not paths:
        raise ValueError(f"no YAML case files found in {cases_dir}")
    case_runs: list[CaseRun] = []
    for path in paths:
        case = EvalCase.from_yaml(path)
        client, pricing = make_offline_pipeline(case) if fake else _real_pipeline()
        requirements = extract_requirements(case.description, client=client)
        architecture = propose_architecture(requirements, client=client)
        cost_estimate = pricing.estimate_monthly_cost(architecture)
        case_runs.append(
            CaseRun(
                score=score_case(case, requirements, architecture, cost_estimate),
                requirements=requirements,
                architecture=architecture,
                cost_estimate=cost_estimate,
            )
        )
    aggregate = _aggregate(case_runs)
    worst = min(case_runs, key=lambda run: run.score.overall_score)
    return EvalRunOutput(cases=case_runs, aggregate=aggregate, worst_case=worst.score.case_name)


def _aggregate(case_runs: list[CaseRun]) -> dict[str, float]:
    means: dict[str, float] = {}
    for name in SCORE_WEIGHTS:
        means[name] = round(sum(run.score.scores[name] for run in case_runs) / len(case_runs), 4)
    means["overall"] = round(sum(run.score.overall_score for run in case_runs) / len(case_runs), 4)
    return means


def _render_report(output: EvalRunOutput, mode: str) -> str:
    lines = [
        "# Eval Report",
        "",
        f"Generated: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M:%S UTC')} - backend: {mode}",
        "",
        "| Case | extraction_accuracy | service_coverage | pillar_completeness | "
        "cost_sanity | overall |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for run in output.cases:
        s = run.score.scores
        lines.append(
            f"| {run.score.case_name} | {s['extraction_accuracy']:.3f} | "
            f"{s['service_coverage']:.3f} | {s['pillar_completeness']:.3f} | "
            f"{s['cost_sanity']:.3f} | {run.score.overall_score:.3f} |"
        )
    lines += [
        "",
        "## Aggregate",
        "",
        f"- Mean overall_score: **{output.aggregate['overall']:.4f}**",
    ]
    for name in SCORE_WEIGHTS:
        lines.append(f"- Mean {name}: {output.aggregate[name]:.4f}")
    worst_run = min(output.cases, key=lambda run: run.score.overall_score)
    lowest_dim = min(SCORE_WEIGHTS, key=lambda name: worst_run.score.scores[name])
    lines += [
        "",
        "## Worst case",
        "",
        f"**{output.worst_case}** (overall {worst_run.score.overall_score:.4f}), dragged down "
        f"by {lowest_dim} ({worst_run.score.scores[lowest_dim]:.4f}).",
        "",
    ]
    return "\n".join(lines)


def write_outputs(output: EvalRunOutput, out_dir: Path, mode: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for run in output.cases:
        payload: dict[str, Any] = {
            "case": run.score.case_name,
            "mode": mode,
            "overall_score": run.score.overall_score,
            "scores": run.score.scores,
            "details": run.score.details,
            "requirements": run.requirements.model_dump(mode="json"),
            "architecture": run.architecture.model_dump(mode="json"),
            "cost_estimate": run.cost_estimate.model_dump(mode="json"),
        }
        (out_dir / f"{run.score.case_name}.json").write_text(json.dumps(payload, indent=2) + "\n")
    (out_dir / "report.md").write_text(_render_report(output, mode))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Score generated architectures against reference cases."
    )
    parser.add_argument("--cases", type=Path, default=Path("evals/reference_cases"))
    parser.add_argument("--out", type=Path, default=Path("evals/results"))
    parser.add_argument(
        "--fake",
        action="store_true",
        help="run fully offline with deterministic fake Bedrock and fixture pricing",
    )
    args = parser.parse_args(argv)
    if not args.cases.is_dir():
        print(f"error: cases directory {args.cases} not found", file=sys.stderr)
        return 2
    mode = "fake" if args.fake else "real"
    output = run_evals(args.cases, fake=args.fake)
    write_outputs(output, args.out, mode)
    print(f"evaluated {len(output.cases)} cases (mode={mode})")
    print(f"aggregate overall_score: {output.aggregate['overall']:.4f}")
    print(f"worst case: {output.worst_case}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

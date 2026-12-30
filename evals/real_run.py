"""Run the full pipeline on the real model and AWS price list, one JSON file per workload.

usage: AWS_PROFILE=... uv run python -m evals.real_run --out results/bedrock

Takes the reference cases and evals/workloads. Workloads that already have a result are
skipped, and the run stops before it passes --max-usd.
"""

import argparse
import json
from pathlib import Path

from app.config import get_settings
from app.errors import AdvisorError
from app.services.architect import propose_architecture
from app.services.bedrock_client import BedrockConverseClient, MeteredConverseClient
from app.services.bedrock_cost import estimate_bedrock_cost
from app.services.extractor import extract_requirements
from app.services.narrator import render_executive_summary, render_technical_writeup
from app.services.pricing import InMemoryPriceCacheStore, PricingService
from evals.scorer import EvalCase, score_case


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-usd", type=float, default=2.0)
    parser.add_argument("--only", help="run a single workload")
    args = parser.parse_args()
    settings = get_settings()
    client = BedrockConverseClient(settings)
    pricing = PricingService(store=InMemoryPriceCacheStore(), ttl_seconds=86400)

    cases = [EvalCase.from_yaml(p) for p in sorted(Path("evals/reference_cases").glob("*.yaml"))]
    jobs: list[tuple[str, str, EvalCase | None]] = [(c.name, c.description, c) for c in cases]
    jobs += [(p.stem, p.read_text(), None) for p in sorted(Path("evals/workloads").glob("*.txt"))]

    args.out.mkdir(parents=True, exist_ok=True)
    spent = 0.0
    for name, description, case in jobs:
        target = args.out / f"{name}.json"
        if target.exists() or (args.only and args.only != name):
            continue
        if spent >= args.max_usd:
            print(f"stopped at ${spent:.2f}")
            return
        metered = MeteredConverseClient(client)
        record: dict = {"workload": name, "model_id": settings.bedrock_model_id}
        try:
            reqs = extract_requirements(description, client=metered)
            record["requirements"] = reqs.model_dump(mode="json")
            arch = propose_architecture(reqs, client=metered)
            record["architecture"] = arch.model_dump(mode="json")
            cost = pricing.estimate_monthly_cost(arch)
            record["cost_estimate"] = cost.model_dump(mode="json")
            record["technical_writeup"] = render_technical_writeup(reqs, arch, cost)
            record["executive_summary"] = render_executive_summary(reqs, arch, cost, client=metered)
            if case is not None:
                record["scores"] = score_case(case, reqs, arch, cost).scores
        except AdvisorError as exc:
            record["error"] = f"{type(exc).__name__}: {exc}"
        usd = estimate_bedrock_cost(
            settings.bedrock_model_id, metered.total_input_tokens, metered.total_output_tokens
        )
        record["usage"] = {
            "calls": metered.calls,
            "seconds": round(metered.total_latency_ms / 1000, 1),
            "input_tokens": metered.total_input_tokens,
            "output_tokens": metered.total_output_tokens,
            "usd": usd,
        }
        spent += usd
        target.write_text(json.dumps(record, indent=2) + "\n")
        print(name, record.get("error", "ok"), record["usage"])
    print(f"spent ${spent:.2f}")


if __name__ == "__main__":
    main()

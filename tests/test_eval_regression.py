import json
from pathlib import Path

from evals.run_eval import run_evals

REPO_ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = REPO_ROOT / "evals" / "baseline.json"


def test_fake_backend_aggregate_meets_baseline() -> None:
    baseline = json.loads(BASELINE_PATH.read_text())
    output = run_evals(REPO_ROOT / "evals" / "reference_cases", fake=True)
    aggregate = output.aggregate["overall"]
    threshold = baseline["min_mean_overall_score"]
    assert aggregate >= threshold, (
        f"aggregate overall_score {aggregate:.4f} is below the baseline threshold {threshold} "
        f"(worst case: {output.worst_case})"
    )

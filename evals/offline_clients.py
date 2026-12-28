"""Offline clients for the eval harness: deterministic fake Bedrock + fixture pricing."""

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from app.services.fake_bedrock import CANNED_ARCHITECTURE, FakeBedrockConverseClient
from app.services.pricing import InMemoryPriceCacheStore, PricingService
from evals.scorer import EvalCase

REPO_ROOT = Path(__file__).resolve().parents[1]
PRICING_FIXTURE_PATH = REPO_ROOT / "tests" / "fixtures" / "pricing_responses.json"

EVAL_PRICING_DIMENSIONS: dict[str, dict[str, float]] = {
    "Amazon ECS Fargate": {"vcpu_hours": 720.0, "gb_hours": 1440.0},
    "Amazon Aurora PostgreSQL": {"instance_hours": 720.0, "storage_gb_months": 200.0},
    "Elastic Load Balancing": {"hours": 730.0},
    "Amazon CloudFront": {"gb_transferred": 2000.0},
    "Amazon S3": {"gb_months": 1000.0},
    "AWS Lambda": {"requests": 5_000_000.0, "gb_seconds": 50_000.0},
    "Amazon DynamoDB": {"gb_months": 500.0},
    "Amazon API Gateway": {"requests": 10_000_000.0},
    "Amazon SQS": {"requests": 20_000_000.0},
    "Amazon Kinesis Data Streams": {"shard_hours": 730.0},
    "Amazon SageMaker": {"instance_hours": 730.0},
}

_PERTURBABLE_FIELDS = (
    "peak_requests_per_second",
    "monthly_data_volume_gb",
    "latency_sensitivity_ms",
    "monthly_budget_usd",
)
_INT_FIELDS = {"latency_sensitivity_ms"}


class StubPricingClient:
    """Offline stand-in for the boto3 pricing client, served from a checked-in fixture."""

    def __init__(self, responses: dict[str, list[dict]]) -> None:
        self._responses = responses
        self.calls: list[dict] = []

    def get_products(self, *, ServiceCode: str, Filters: list | None = None, **kwargs) -> dict:
        self.calls.append({"service_code": ServiceCode, "filters": Filters})
        products = [
            product
            for product in self._responses.get(ServiceCode, [])
            if all(
                product["product"]["attributes"].get(f["Field"]) == f["Value"]
                for f in Filters or []
            )
        ]
        return {"FormatVersion": "aws_v1", "PriceList": [json.dumps(p) for p in products]}


def load_pricing_fixture() -> dict[str, list[dict]]:
    return json.loads(PRICING_FIXTURE_PATH.read_text())


def build_canned_inputs(case: EvalCase) -> dict[str, dict[str, Any]]:
    """Case-aware canned tool inputs: near-perfect but deterministically imperfect."""
    return {
        "WorkloadRequirements": _requirements_payload(case),
        "ProposedArchitecture": _architecture_payload(case),
    }


def _requirements_payload(case: EvalCase) -> dict[str, Any]:
    payload = case.expected_requirements.model_dump(mode="json")
    wrong_count = (int(hashlib.sha256(case.name.encode()).hexdigest(), 16) % 3) + 1
    for field in _PERTURBABLE_FIELDS[:wrong_count]:
        value = payload.get(field)
        perturbed = 123 if value is None else float(value) * 1.3 + 0.5
        payload[field] = int(round(perturbed)) if field in _INT_FIELDS else round(perturbed, 2)
    return payload


def _architecture_payload(case: EvalCase) -> dict[str, Any]:
    workload_name = case.expected_requirements.workload_name
    components = [
        {
            "aws_service": service,
            "role_in_architecture": f"Core building block of the {workload_name} workload.",
            "justification": f"Required service for the {case.name} reference design.",
            "pricing_dimensions": copy.deepcopy(EVAL_PRICING_DIMENSIONS.get(service, {})),
            "rejected_alternatives": [],
        }
        for service in case.expected_services
    ]
    return {
        "summary": f"Deterministic offline reference design for {workload_name}.",
        "components": components,
        "wellarchitected": copy.deepcopy(CANNED_ARCHITECTURE["wellarchitected"]),
    }


def make_offline_pipeline(
    case: EvalCase,
) -> tuple[FakeBedrockConverseClient, PricingService]:
    client = FakeBedrockConverseClient(canned_inputs=build_canned_inputs(case))
    pricing = PricingService(
        client=StubPricingClient(load_pricing_fixture()),
        store=InMemoryPriceCacheStore(),
        ttl_seconds=3600,
    )
    return client, pricing

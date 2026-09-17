import json

import pytest

from app.logging_config import JsonFormatter
from app.metrics import MetricsRegistry
from app.services.bedrock_cost import estimate_bedrock_cost


def test_json_formatter_emits_parseable_json_with_extra_fields() -> None:
    import logging

    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname="x",
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    record.run_id = "abc-123"
    record.latency_ms = 42.5
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "hello world"
    assert payload["logger"] == "app.test"
    assert payload["level"] == "INFO"
    assert payload["run_id"] == "abc-123"
    assert payload["latency_ms"] == 42.5
    assert "timestamp" in payload


def test_metrics_registry_renders_prometheus_format() -> None:
    registry = MetricsRegistry()
    registry.record_run(input_tokens=100, output_tokens=50, bedrock_cost_usd=0.00105)
    registry.record_failure()
    text = registry.render()
    assert "# TYPE bedrock_advisor_runs_total counter" in text
    assert "bedrock_advisor_runs_total 1" in text
    assert "bedrock_advisor_failures_total 1" in text
    assert "bedrock_advisor_input_tokens_total 100" in text
    assert "bedrock_advisor_output_tokens_total 50" in text
    assert "bedrock_advisor_cost_usd_total 0.00105" in text


def test_estimate_bedrock_cost_uses_model_price_table() -> None:
    model = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
    assert estimate_bedrock_cost(model, 0, 0) == 0.0
    assert estimate_bedrock_cost(model, 1_000_000, 1_000_000) == pytest.approx(18.0)
    assert estimate_bedrock_cost(model, 288, 144) == pytest.approx(0.003024)


def test_estimate_bedrock_cost_falls_back_for_unknown_model() -> None:
    assert estimate_bedrock_cost("some-unknown-model", 1_000_000, 0) == pytest.approx(3.0)

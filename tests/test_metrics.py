from app.metrics import REGISTRY


def _snapshot() -> dict:
    return {
        "runs": REGISTRY.runs_total,
        "failures": REGISTRY.failures_total,
        "input_tokens": REGISTRY.input_tokens_total,
        "output_tokens": REGISTRY.output_tokens_total,
        "cost_usd": REGISTRY.bedrock_cost_usd_total,
    }


def test_metrics_endpoint_exposes_counters(api_client) -> None:
    response = api_client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    for name in ("runs", "failures", "input_tokens", "output_tokens", "cost_usd"):
        assert f"# TYPE bedrock_advisor_{name}_total counter" in response.text


def test_metrics_increment_on_run_and_failure(api_client, fake_bedrock) -> None:
    before = _snapshot()
    response = api_client.post(
        "/api/v1/advisory",
        json={"description": "A customer portal doing 250 requests per second."},
    )
    assert response.status_code == 201
    after_success = _snapshot()
    assert after_success["runs"] == before["runs"] + 1
    assert after_success["input_tokens"] > before["input_tokens"]
    assert after_success["output_tokens"] > before["output_tokens"]
    assert after_success["cost_usd"] > before["cost_usd"]

    fake_bedrock.set_canned_input("WorkloadRequirements", {"workload_name": "broken"})
    failed = api_client.post(
        "/api/v1/advisory",
        json={"description": "A customer portal doing 250 requests per second."},
    )
    assert failed.status_code == 502
    after_failure = _snapshot()
    assert after_failure["failures"] == after_success["failures"] + 1


def test_request_id_header_present_and_echoed(api_client) -> None:
    response = api_client.get("/healthz", headers={"X-Request-ID": "my-request-123"})
    assert response.headers["X-Request-ID"] == "my-request-123"
    generated = api_client.get("/healthz")
    assert generated.headers["X-Request-ID"]
    assert len(generated.headers["X-Request-ID"]) == 32

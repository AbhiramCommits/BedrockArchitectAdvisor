import pytest


def test_post_advisory_end_to_end(api_client) -> None:
    response = api_client.post(
        "/api/v1/advisory",
        json={
            "description": "A customer portal doing 250 requests per second with user accounts.",
            "budget_usd": 10.0,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["requirements"]["workload_type"] == "web_app"
    assert body["architecture"]["summary"]
    assert body["cost_estimate"]["total_monthly_usd"] == pytest.approx(380.00)
    assert body["cost_estimate"]["confidence"] == "high"
    assert body["technical_writeup"]
    assert body["executive_summary"]
    assert body["budget_status"] == "over"
    assert len(body["cost_reduction_suggestions"]) == 3

    run_id = body["run_id"]
    fetched = api_client.get(f"/api/v1/advisory/{run_id}")
    assert fetched.status_code == 200
    assert fetched.json()["run_id"] == run_id
    assert fetched.json()["budget_status"] == "over"

    technical = api_client.get(f"/api/v1/advisory/{run_id}/summary?audience=technical")
    assert technical.status_code == 200
    assert technical.headers["content-type"].startswith("text/markdown")
    assert "## Components" in technical.text

    executive = api_client.get(f"/api/v1/advisory/{run_id}/summary?audience=executive")
    assert executive.status_code == 200
    assert executive.text == body["executive_summary"]


def test_post_advisory_budget_under(api_client) -> None:
    response = api_client.post(
        "/api/v1/advisory",
        json={
            "description": "A customer portal doing 250 requests per second with user accounts.",
            "budget_usd": 100000.0,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["budget_status"] == "under"
    assert body["cost_reduction_suggestions"] == []


def test_runs_pagination(api_client) -> None:
    for _ in range(2):
        api_client.post(
            "/api/v1/advisory",
            json={"description": "A customer portal doing 250 requests per second."},
        )
    response = api_client.get("/api/v1/runs?limit=1&offset=0")
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 1
    assert body["total"] == 2
    assert body["limit"] == 1
    assert body["offset"] == 0
    assert "description_preview" in body["items"][0]


def test_missing_run_returns_404(api_client) -> None:
    response = api_client.get("/api/v1/advisory/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


def test_model_failure_returns_problem_json(api_client, fake_bedrock) -> None:
    fake_bedrock.set_canned_input("WorkloadRequirements", {"workload_name": "broken"})
    response = api_client.post(
        "/api/v1/advisory",
        json={"description": "A customer portal doing 250 requests per second."},
    )
    assert response.status_code == 502
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["type"].endswith("requirement-extraction-failed")
    assert body["title"] == "ExtractionError"
    assert body["status"] == 502
    assert body["detail"]
    assert body["instance"] == "/api/v1/advisory"

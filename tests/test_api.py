from fastapi.testclient import TestClient

from app.main import create_app


def test_healthz_returns_200() -> None:
    client = TestClient(create_app())
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_advisory_is_not_implemented() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/advisories",
        json={"raw_workload_description": "a simple web app behind a load balancer"},
    )
    assert response.status_code == 501

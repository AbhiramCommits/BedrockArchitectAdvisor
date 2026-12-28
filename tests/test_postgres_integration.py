"""Full API flow against a real Postgres (docker-compose db or CI service container)."""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db import get_db
from app.deps import get_bedrock_client_dep, get_pricing_service_dep
from app.main import create_app
from app.models import Base
from app.models.pricing import PriceCache
from app.services.fake_bedrock import FakeBedrockConverseClient
from app.services.pricing import PricingService, SqlAlchemyPriceCacheStore
from evals.offline_clients import StubPricingClient, load_pricing_fixture

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://advisor:advisor@localhost:5434/advisor"
)


def _connect():
    engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args={"connect_timeout": 2})
    try:
        with engine.connect():
            pass
    except Exception as exc:
        pytest.skip(f"Postgres not reachable at {DATABASE_URL}: {exc}")
    return engine


@pytest.fixture(scope="module")
def pg_engine():
    engine = _connect()
    Base.metadata.create_all(engine)
    yield engine


@pytest.fixture
def pg_client(pg_engine):
    session_factory = sessionmaker(bind=pg_engine, autocommit=False, autoflush=False)
    fake = FakeBedrockConverseClient()
    pricing = PricingService(
        client=StubPricingClient(load_pricing_fixture()),
        store=SqlAlchemyPriceCacheStore(session_factory),
        ttl_seconds=3600,
    )

    def override_get_db() -> Iterator[Session]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_bedrock_client_dep] = lambda: fake
    app.dependency_overrides[get_pricing_service_dep] = lambda: pricing
    app.dependency_overrides[get_settings] = lambda: Settings(
        use_fake_bedrock=True, database_url=DATABASE_URL
    )
    with TestClient(app) as client:
        yield client


def test_full_advisory_flow_against_postgres(pg_client, pg_engine) -> None:
    response = pg_client.post(
        "/api/v1/advisory",
        json={
            "description": "A customer portal doing 250 requests per second with user accounts.",
            "budget_usd": 10.0,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "complete"
    assert body["model_id"]
    assert body["cost_estimate"]["total_monthly_usd"] == pytest.approx(242.75)
    assert body["budget_status"] == "over"
    assert len(body["cost_reduction_suggestions"]) == 3
    run_id = body["run_id"]

    assert pg_client.get(f"/api/v1/advisory/{run_id}").status_code == 200
    summary = pg_client.get(f"/api/v1/advisory/{run_id}/summary?audience=technical")
    assert summary.status_code == 200
    assert summary.headers["content-type"].startswith("text/markdown")
    runs = pg_client.get("/api/v1/runs")
    assert runs.status_code == 200
    assert runs.json()["total"] >= 1

    with pg_engine.connect() as conn:
        cached_codes = set(conn.execute(select(PriceCache.service_code)).scalars())
    assert "AmazonECS" in cached_codes
    assert "AmazonRDS" in cached_codes

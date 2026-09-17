import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_db
from app.deps import get_bedrock_client_dep, get_pricing_service_dep
from app.main import create_app
from app.models import Base
from app.services.fake_bedrock import FakeBedrockConverseClient
from app.services.pricing import InMemoryPriceCacheStore, PricingService

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "pricing_responses.json"


class StubPricingClient:
    """Offline stand-in for the boto3 pricing client, served from a checked-in fixture."""

    def __init__(self, responses: dict[str, list[dict]]) -> None:
        self._responses = responses
        self.calls: list[dict] = []

    def get_products(self, *, ServiceCode: str, Filters: list | None = None, **kwargs) -> dict:
        self.calls.append({"service_code": ServiceCode, "filters": Filters})
        products = self._responses.get(ServiceCode, [])
        return {"FormatVersion": "aws_v1", "PriceList": [json.dumps(p) for p in products]}


@pytest.fixture
def pricing_responses() -> dict:
    return json.loads(FIXTURE_PATH.read_text())


@pytest.fixture
def stub_pricing_client(pricing_responses: dict) -> StubPricingClient:
    return StubPricingClient(pricing_responses)


@pytest.fixture
def pricing_service(stub_pricing_client: StubPricingClient) -> PricingService:
    return PricingService(
        client=stub_pricing_client,
        store=InMemoryPriceCacheStore(),
        ttl_seconds=3600,
    )


@pytest.fixture
def fake_bedrock() -> FakeBedrockConverseClient:
    return FakeBedrockConverseClient()


@pytest.fixture
def test_engine():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)


@pytest.fixture
def api_client(
    test_engine, fake_bedrock: FakeBedrockConverseClient, pricing_service: PricingService
):
    testing_session = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)

    def override_get_db() -> Iterator[Session]:
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_bedrock_client_dep] = lambda: fake_bedrock
    app.dependency_overrides[get_pricing_service_dep] = lambda: pricing_service
    with TestClient(app) as client:
        yield client

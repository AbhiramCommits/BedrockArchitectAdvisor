from collections.abc import Iterator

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
from evals.offline_clients import StubPricingClient, load_pricing_fixture


@pytest.fixture
def pricing_responses() -> dict:
    return load_pricing_fixture()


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

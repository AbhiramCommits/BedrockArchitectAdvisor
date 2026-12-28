import copy
import json
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.errors import PricingLookupError
from app.models import Base
from app.schemas.architecture import ProposedArchitecture
from app.schemas.pricing import CostConfidence
from app.services.fake_bedrock import CANNED_ARCHITECTURE
from app.services.pricing import (
    ALIASES,
    SERVICES,
    InMemoryPriceCacheStore,
    PricingService,
    SqlAlchemyPriceCacheStore,
)
from evals.offline_clients import StubPricingClient

ECS_FILTERS = SERVICES["Amazon ECS Fargate"].dimensions["vcpu_hours"].filters


def _arch() -> ProposedArchitecture:
    return ProposedArchitecture.model_validate(CANNED_ARCHITECTURE)


def test_get_unit_price_parses_fixture_decimal(pricing_service, stub_pricing_client) -> None:
    price = pricing_service.get_unit_price("AmazonECS", ECS_FILTERS)
    assert price == Decimal("0.04048")
    assert stub_pricing_client.calls[0]["service_code"] == "AmazonECS"
    assert stub_pricing_client.calls[0]["filters"][0]["Type"] == "TERM_MATCH"


def test_get_unit_price_caches_by_filters_hash(pricing_service, stub_pricing_client) -> None:
    pricing_service.get_unit_price("AmazonECS", ECS_FILTERS)
    pricing_service.get_unit_price("AmazonECS", ECS_FILTERS)
    assert len(stub_pricing_client.calls) == 1


def test_get_unit_price_refetches_after_ttl_expiry(stub_pricing_client) -> None:
    service = PricingService(
        client=stub_pricing_client, store=InMemoryPriceCacheStore(), ttl_seconds=0
    )
    service.get_unit_price("AmazonECS", ECS_FILTERS)
    service.get_unit_price("AmazonECS", ECS_FILTERS)
    assert len(stub_pricing_client.calls) == 2


def test_estimate_monthly_cost_prices_all_components(pricing_service) -> None:
    cost = pricing_service.estimate_monthly_cost(_arch())
    ecs = next(item for item in cost.line_items if item.aws_service == "Amazon ECS Fargate")
    aurora = next(
        item for item in cost.line_items if item.aws_service == "Amazon Aurora PostgreSQL"
    )
    assert ecs.monthly_cost_usd == pytest.approx(35.55)
    assert aurora.monthly_cost_usd == pytest.approx(207.20)
    assert cost.total_monthly_usd == pytest.approx(242.75)
    assert cost.currency == "USD"
    assert cost.confidence is CostConfidence.HIGH
    assert cost.unpriced_components == []


def test_unmapped_service_is_unpriced_with_warning(pricing_service) -> None:
    payload = CANNED_ARCHITECTURE.copy()
    payload["components"] = [
        *CANNED_ARCHITECTURE["components"],
        {
            "aws_service": "Some Custom SaaS",
            "role_in_architecture": "third party thing",
            "justification": "customer insisted",
            "pricing_dimensions": {"flat_fee": 1.0},
            "rejected_alternatives": [],
        },
    ]
    arch = ProposedArchitecture.model_validate(payload)
    cost = pricing_service.estimate_monthly_cost(arch)
    item = next(i for i in cost.line_items if i.aws_service == "Some Custom SaaS")
    assert item.monthly_cost_usd is None
    assert any("no prices configured" in w for w in item.warnings)
    assert "Some Custom SaaS" in cost.unpriced_components
    assert cost.confidence is CostConfidence.MEDIUM
    assert cost.total_monthly_usd == pytest.approx(242.75)


def test_unknown_dimension_warns_but_keeps_priced_dimensions(pricing_service) -> None:
    payload = CANNED_ARCHITECTURE.copy()
    payload["components"] = [
        {
            "aws_service": "Amazon ECS Fargate",
            "role_in_architecture": "compute",
            "justification": "serverless",
            "pricing_dimensions": {"vcpu_hours": 720.0, "widget_hours": 10.0},
            "rejected_alternatives": [],
        }
    ]
    arch = ProposedArchitecture.model_validate(payload)
    cost = pricing_service.estimate_monthly_cost(arch)
    item = cost.line_items[0]
    assert item.monthly_cost_usd == pytest.approx(29.15)
    assert any("widget_hours" in w for w in item.warnings)


@pytest.mark.parametrize(
    ("name", "key"), [(name, key) for name, s in SERVICES.items() for key in s.dimensions]
)
def test_every_dimension_selects_one_real_price(pricing_service, name, key) -> None:
    service = SERVICES[name]
    assert pricing_service.get_unit_price(service.code, service.dimensions[key].filters) > 0


def test_aliases_point_to_catalog_names() -> None:
    assert set(ALIASES.values()) <= set(SERVICES)


def test_free_tier_is_skipped(pricing_service) -> None:
    storage = SERVICES["Amazon DynamoDB"].dimensions["gb_months"].filters
    assert pricing_service.get_unit_price("AmazonDynamoDB", storage) == Decimal("0.25")


def test_filters_that_match_several_prices_are_refused(pricing_service) -> None:
    with pytest.raises(PricingLookupError, match="different prices"):
        pricing_service.get_unit_price("AmazonRDS", {"usagetype": "InstanceUsage:db.r6g.large"})


def test_partly_priced_component_lowers_the_confidence(pricing_service) -> None:
    payload = copy.deepcopy(CANNED_ARCHITECTURE)
    payload["components"][0]["pricing_dimensions"]["widget_hours"] = 1.0
    cost = pricing_service.estimate_monthly_cost(ProposedArchitecture.model_validate(payload))
    assert cost.confidence is CostConfidence.MEDIUM


def test_parse_usd_prices_ignores_malformed_entries() -> None:
    response = {
        "PriceList": [
            json.dumps({"terms": {"OnDemand": {}}}),
            "not valid json",
            json.dumps(
                {
                    "terms": {
                        "OnDemand": {
                            "SKU": {
                                "priceDimensions": {
                                    "PD": {
                                        "pricePerUnit": {"USD": "0.5"},
                                    }
                                }
                            }
                        }
                    }
                }
            ),
        ]
    }
    assert PricingService._parse_usd_prices(response) == [Decimal("0.5")]


def test_empty_price_list_raises_typed_error() -> None:
    service = PricingService(
        client=StubPricingClient({}), store=InMemoryPriceCacheStore(), ttl_seconds=3600
    )
    with pytest.raises(PricingLookupError):
        service.get_unit_price("AmazonECS", ECS_FILTERS)


def test_failed_lookup_degrades_to_unpriced_with_warning() -> None:
    service = PricingService(
        client=StubPricingClient({}), store=InMemoryPriceCacheStore(), ttl_seconds=3600
    )
    cost = service.estimate_monthly_cost(_arch())
    assert cost.total_monthly_usd is None
    assert cost.confidence is CostConfidence.LOW
    assert len(cost.unpriced_components) == 2
    assert all(any(item.warnings) for item in cost.line_items)


def test_sql_price_cache_store_round_trip() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    store = SqlAlchemyPriceCacheStore(sessionmaker(bind=engine, autocommit=False, autoflush=False))
    assert store.get("AmazonECS", "hash1") is None
    store.put("AmazonECS", "hash1", Decimal("0.04048"), "USD")
    cached = store.get("AmazonECS", "hash1")
    assert cached is not None
    assert cached.unit_price == Decimal("0.04048")
    assert cached.currency == "USD"
    store.put("AmazonECS", "hash1", Decimal("0.05000"), "USD")
    refreshed = store.get("AmazonECS", "hash1")
    assert refreshed is not None
    assert refreshed.unit_price == Decimal("0.05000")

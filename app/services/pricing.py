import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

import boto3
from sqlalchemy.orm import Session, sessionmaker

from app.errors import PricingLookupError
from app.models.pricing import PriceCache
from app.schemas.architecture import ArchitectureComponent, ProposedArchitecture
from app.schemas.pricing import ComponentCostLineItem, CostConfidence, CostEstimate

AWS_PRICING_REGION = "us-east-1"

SERVICE_CODE_MAP: dict[str, str] = {
    "Amazon EC2": "AmazonEC2",
    "Amazon ECS": "AmazonECS",
    "Amazon ECS Fargate": "AmazonECS",
    "AWS Fargate": "AmazonECS",
    "AWS Lambda": "AWSLambda",
    "Amazon RDS": "AmazonRDS",
    "Amazon Aurora": "AmazonRDS",
    "Amazon Aurora PostgreSQL": "AmazonRDS",
    "Amazon S3": "AmazonS3",
    "Amazon DynamoDB": "AmazonDynamoDB",
    "Amazon CloudFront": "AmazonCloudFront",
    "Elastic Load Balancing": "AWSELB",
    "Application Load Balancer": "AWSELB",
    "Amazon API Gateway": "AmazonAPIGateway",
    "Amazon SQS": "AmazonSQS",
    "Amazon OpenSearch Service": "AmazonOpenSearchService",
    "Amazon Kinesis Data Streams": "AmazonKinesis",
    "Amazon SageMaker": "AmazonSageMaker",
}


@dataclass(frozen=True)
class DimensionPlan:
    """TERM_MATCH filters that select one OnDemand SKU for a costing dimension."""

    filters: dict[str, str]


SERVICE_PRICING: dict[str, dict[str, DimensionPlan]] = {
    "AmazonEC2": {
        "instance_hours": DimensionPlan(
            filters={
                "instanceType": "m5.large",
                "location": "US East (N. Virginia)",
                "operatingSystem": "Linux",
                "preInstalledSw": "NA",
                "tenancy": "Shared",
                "capacitystatus": "Used",
            }
        ),
    },
    "AmazonECS": {
        "vcpu_hours": DimensionPlan(
            filters={
                "group": "AWS Fargate",
                "groupDescription": "Compute (vCPU)",
                "location": "US East (N. Virginia)",
                "operatingSystem": "Linux",
            }
        ),
        "gb_hours": DimensionPlan(
            filters={
                "group": "AWS Fargate",
                "groupDescription": "Memory (GB)",
                "location": "US East (N. Virginia)",
                "operatingSystem": "Linux",
            }
        ),
    },
    "AWSLambda": {
        "requests": DimensionPlan(
            filters={"group": "AWS-Lambda-Requests", "location": "US East (N. Virginia)"}
        ),
        "gb_seconds": DimensionPlan(
            filters={
                "group": "AWS-Lambda-Duration",
                "groupDescription": "Duration",
                "location": "US East (N. Virginia)",
            }
        ),
    },
    "AmazonRDS": {
        "instance_hours": DimensionPlan(
            filters={
                "instanceType": "db.r6g.large",
                "databaseEngine": "Aurora PostgreSQL",
                "deploymentOption": "Single-AZ",
                "location": "US East (N. Virginia)",
            }
        ),
        "storage_gb_months": DimensionPlan(
            filters={
                "group": "RDS-Storage",
                "databaseEngine": "Aurora PostgreSQL",
                "location": "US East (N. Virginia)",
            }
        ),
    },
    "AmazonS3": {
        "gb_months": DimensionPlan(
            filters={
                "group": "S3-Storage",
                "groupDescription": "General Purpose",
                "location": "US East (N. Virginia)",
            }
        ),
        "requests": DimensionPlan(
            filters={
                "group": "S3-API-Tier1",
                "groupDescription": "PUT/COPY/POST/LIST",
                "location": "US East (N. Virginia)",
            }
        ),
    },
    "AmazonDynamoDB": {
        "gb_months": DimensionPlan(
            filters={
                "group": "DDB-BilledStorage",
                "groupDescription": "Storage",
                "location": "US East (N. Virginia)",
            }
        ),
        "write_request_units": DimensionPlan(
            filters={
                "group": "DDB-WriteUnits",
                "groupDescription": "On Demand Write Throughput",
                "location": "US East (N. Virginia)",
            }
        ),
        "read_request_units": DimensionPlan(
            filters={
                "group": "DDB-ReadUnits",
                "groupDescription": "On Demand Read Throughput",
                "location": "US East (N. Virginia)",
            }
        ),
    },
    "AmazonCloudFront": {
        "gb_transferred": DimensionPlan(
            filters={
                "group": "CF-Requests-Transfer",
                "groupDescription": "Data Transfer Out",
                "location": "US East (N. Virginia)",
            }
        ),
        "requests": DimensionPlan(
            filters={
                "group": "CF-Requests-Transfer",
                "groupDescription": "HTTPS Requests",
                "location": "US East (N. Virginia)",
            }
        ),
    },
    "AWSELB": {
        "hours": DimensionPlan(
            filters={
                "group": "ELB:Balancer",
                "groupDescription": "LoadBalancerUsage",
                "location": "US East (N. Virginia)",
            }
        ),
    },
    "AmazonAPIGateway": {
        "requests": DimensionPlan(
            filters={
                "group": "ApiGatewayRequest",
                "groupDescription": "API Request",
                "location": "US East (N. Virginia)",
            }
        ),
    },
    "AmazonSQS": {
        "requests": DimensionPlan(
            filters={
                "group": "SQS-Requests",
                "groupDescription": "Standard Queue",
                "location": "US East (N. Virginia)",
            }
        ),
    },
    "AmazonOpenSearchService": {
        "instance_hours": DimensionPlan(
            filters={
                "instanceType": "r6g.large.search",
                "location": "US East (N. Virginia)",
                "usageType": "ESInstance",
            }
        ),
    },
    "AmazonKinesis": {
        "shard_hours": DimensionPlan(
            filters={
                "group": "Kinesis",
                "groupDescription": "Shard Hour",
                "location": "US East (N. Virginia)",
            }
        ),
    },
    "AmazonSageMaker": {
        "instance_hours": DimensionPlan(
            filters={
                "instanceType": "ml.c5.large",
                "location": "US East (N. Virginia)",
                "usageType": "USE2-CPU-Hours:Inference",
            }
        ),
    },
}


class PricingClient(Protocol):
    def get_products(self, **kwargs: Any) -> dict[str, Any]: ...


@dataclass(frozen=True)
class CachedPrice:
    unit_price: Decimal
    currency: str
    fetched_at: datetime


class PriceCacheStore(Protocol):
    def get(self, service_code: str, filters_hash: str) -> CachedPrice | None: ...

    def put(
        self, service_code: str, filters_hash: str, unit_price: Decimal, currency: str
    ) -> None: ...


class InMemoryPriceCacheStore:
    """Ephemeral cache for tests and offline runs; never touches a database."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], CachedPrice] = {}

    def get(self, service_code: str, filters_hash: str) -> CachedPrice | None:
        return self._entries.get((service_code, filters_hash))

    def put(self, service_code: str, filters_hash: str, unit_price: Decimal, currency: str) -> None:
        self._entries[(service_code, filters_hash)] = CachedPrice(
            unit_price=unit_price, currency=currency, fetched_at=datetime.now(UTC)
        )


class SqlAlchemyPriceCacheStore:
    """Price cache persisted in the PostgreSQL price_cache table."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get(self, service_code: str, filters_hash: str) -> CachedPrice | None:
        with self._session_factory() as db:
            row = db.get(PriceCache, (service_code, filters_hash))
            if row is None:
                return None
            return CachedPrice(
                unit_price=row.unit_price, currency=row.currency, fetched_at=row.fetched_at
            )

    def put(self, service_code: str, filters_hash: str, unit_price: Decimal, currency: str) -> None:
        now = datetime.now(UTC)
        with self._session_factory() as db:
            row = db.get(PriceCache, (service_code, filters_hash))
            if row is None:
                db.add(
                    PriceCache(
                        service_code=service_code,
                        filters_hash=filters_hash,
                        unit_price=unit_price,
                        currency=currency,
                        fetched_at=now,
                    )
                )
            else:
                row.unit_price = unit_price
                row.currency = currency
                row.fetched_at = now
            db.commit()


class PricingService:
    """AWS Pricing lookups with TTL-based caching and per-architecture cost estimates."""

    def __init__(
        self,
        *,
        store: PriceCacheStore,
        ttl_seconds: int,
        client: PricingClient | None = None,
    ) -> None:
        self._store = store
        self._ttl = timedelta(seconds=ttl_seconds)
        self._client = client or boto3.client("pricing", region_name=AWS_PRICING_REGION)

    def get_unit_price(self, service_code: str, filters: dict[str, str]) -> Decimal:
        """Return the cached (if fresh) or fetched OnDemand USD unit price."""
        filters_hash = self._hash_filters(filters)
        cached = self._store.get(service_code, filters_hash)
        if cached is not None and self._is_fresh(cached):
            return cached.unit_price
        unit_price = self._fetch_unit_price(service_code, filters)
        self._store.put(service_code, filters_hash, unit_price, "USD")
        return unit_price

    def estimate_monthly_cost(self, arch: ProposedArchitecture) -> CostEstimate:
        line_items = [self._estimate_component(component) for component in arch.components]
        unpriced = [item.aws_service for item in line_items if item.monthly_cost_usd is None]
        priced_count = len(line_items) - len(unpriced)
        total = sum(item.monthly_cost_usd or 0.0 for item in line_items)
        if priced_count == len(line_items):
            confidence = CostConfidence.HIGH
        elif priced_count >= len(line_items) / 2:
            confidence = CostConfidence.MEDIUM
        else:
            confidence = CostConfidence.LOW
        return CostEstimate(
            line_items=line_items,
            total_monthly_usd=round(total, 2) if priced_count else None,
            currency="USD" if priced_count else None,
            confidence=confidence,
            unpriced_components=unpriced,
        )

    def _estimate_component(self, component: ArchitectureComponent) -> ComponentCostLineItem:
        service_code = SERVICE_CODE_MAP.get(component.aws_service)
        if service_code is None:
            return ComponentCostLineItem(
                aws_service=component.aws_service,
                monthly_cost_usd=None,
                currency=None,
                warnings=[f"no AWS Pricing service-code mapping for '{component.aws_service}'"],
            )
        plan = SERVICE_PRICING.get(service_code)
        if not plan:
            return ComponentCostLineItem(
                aws_service=component.aws_service,
                monthly_cost_usd=None,
                currency=None,
                warnings=[f"no pricing plan configured for service code {service_code}"],
            )
        warnings: list[str] = []
        total = Decimal("0")
        for dimension, quantity in component.pricing_dimensions.items():
            dimension_plan = plan.get(dimension)
            if dimension_plan is None:
                warnings.append(
                    f"dimension '{dimension}' of {component.aws_service} has no configured "
                    "pricing plan"
                )
                continue
            try:
                unit_price = self.get_unit_price(service_code, dimension_plan.filters)
            except PricingLookupError as exc:
                warnings.append(f"pricing lookup failed for {component.aws_service}: {exc}")
                continue
            total += unit_price * Decimal(str(quantity))
        if total == 0:
            return ComponentCostLineItem(
                aws_service=component.aws_service,
                monthly_cost_usd=None,
                currency=None,
                warnings=warnings,
            )
        return ComponentCostLineItem(
            aws_service=component.aws_service,
            monthly_cost_usd=float(round(total, 2)),
            currency="USD",
            warnings=warnings,
        )

    @staticmethod
    def _hash_filters(filters: dict[str, str]) -> str:
        canonical = json.dumps(dict(sorted(filters.items())), sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _is_fresh(self, cached: CachedPrice) -> bool:
        age = datetime.now(UTC) - cached.fetched_at
        return age < self._ttl

    def _fetch_unit_price(self, service_code: str, filters: dict[str, str]) -> Decimal:
        aws_filters = [
            {"Type": "TERM_MATCH", "Field": key, "Value": str(value)}
            for key, value in sorted(filters.items())
        ]
        try:
            response = self._client.get_products(ServiceCode=service_code, Filters=aws_filters)
        except Exception as exc:
            raise PricingLookupError(
                f"AWS Pricing lookup failed for {service_code}: {exc}"
            ) from exc
        prices = self._parse_usd_prices(response)
        if not prices:
            raise PricingLookupError(
                f"AWS Pricing returned no OnDemand USD prices for {service_code}"
            )
        return prices[0]

    @staticmethod
    def _parse_usd_prices(response: dict[str, Any]) -> list[Decimal]:
        prices: list[Decimal] = []
        for raw in response.get("PriceList") or []:
            try:
                product = json.loads(raw)
            except json.JSONDecodeError:
                continue
            on_demand = (product.get("terms") or {}).get("OnDemand") or {}
            for sku_terms in on_demand.values():
                for dimension in (sku_terms.get("priceDimensions") or {}).values():
                    usd = (dimension.get("pricePerUnit") or {}).get("USD")
                    if usd is not None:
                        try:
                            prices.append(Decimal(usd))
                        except InvalidOperation:
                            continue
        return prices

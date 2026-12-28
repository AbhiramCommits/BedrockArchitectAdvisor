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


@dataclass(frozen=True)
class Dimension:
    """One costing dimension: what a unit is, and the filters that select its price."""

    unit: str
    filters: dict[str, str]


@dataclass(frozen=True)
class Service:
    code: str
    dimensions: dict[str, Dimension]


def _d(unit: str, usagetype: str, **more: str) -> Dimension:
    return Dimension(unit=unit, filters={"usagetype": usagetype, **more})


_AURORA = {"databaseEngine": "Aurora PostgreSQL"}
_POSTGRES = {"databaseEngine": "PostgreSQL"}
_ALB = {"operation": "LoadBalancing:Application"}
_NLB = {"operation": "LoadBalancing:Network"}

# Usage types of us-east-1. Each must select exactly one price.
SERVICES: dict[str, Service] = {
    "Amazon EC2": Service(
        "AmazonEC2",
        {
            "instance_hours": _d(
                "hours of m5.large Linux, all instances added up",
                "BoxUsage:m5.large",
                operation="RunInstances",
            )
        },
    ),
    "Amazon ECS Fargate": Service(
        "AmazonECS",
        {
            "vcpu_hours": _d("vCPU-hours, all tasks", "USE1-Fargate-vCPU-Hours:perCPU"),
            "gb_hours": _d("GB-hours of memory, all tasks", "USE1-Fargate-GB-Hours"),
        },
    ),
    "Amazon EKS": Service(
        "AmazonEKS", {"cluster_hours": _d("cluster-hours", "USE1-AmazonEKS-Hours:perCluster")}
    ),
    "AWS Lambda": Service(
        "AWSLambda",
        {
            "requests": _d("invocations", "Request"),
            "gb_seconds": _d("GB-seconds", "Lambda-GB-Second"),
        },
    ),
    "Amazon Aurora PostgreSQL": Service(
        "AmazonRDS",
        {
            "instance_hours": _d(
                "hours of db.r6g.large, writer and readers added up",
                "InstanceUsage:db.r6g.large",
                **_AURORA,
            ),
            "storage_gb_months": _d("GB-months", "Aurora:StorageUsage", **_AURORA),
            "io_requests": _d("I/O requests", "Aurora:StorageIOUsage", **_AURORA),
        },
    ),
    "Amazon RDS for PostgreSQL": Service(
        "AmazonRDS",
        {
            "instance_hours": _d(
                "hours of db.r6g.large in one AZ", "InstanceUsage:db.r6g.large", **_POSTGRES
            ),
            "multi_az_instance_hours": _d(
                "hours of a db.r6g.large pair in two AZs",
                "Multi-AZUsage:db.r6g.large",
                **_POSTGRES,
            ),
            "storage_gb_months": _d("GB-months of gp3 in one AZ", "RDS:GP3-Storage", **_POSTGRES),
            "multi_az_storage_gb_months": _d(
                "GB-months of gp3 in two AZs", "RDS:Multi-AZ-GP3-Storage", **_POSTGRES
            ),
        },
    ),
    "Amazon ElastiCache": Service(
        "AmazonElastiCache",
        {
            "node_hours": _d(
                "hours of cache.r6g.large with Valkey, all nodes",
                "NodeUsage:cache.r6g.large",
                cacheEngine="Valkey",
            )
        },
    ),
    "Amazon S3": Service(
        "AmazonS3",
        {
            "gb_months": _d("GB-months in S3 Standard", "TimedStorage-ByteHrs"),
            "requests": _d("PUT, COPY, POST and LIST requests", "Requests-Tier1"),
        },
    ),
    "Amazon DynamoDB": Service(
        "AmazonDynamoDB",
        {
            "gb_months": _d("GB-months", "TimedStorage-ByteHrs"),
            "write_request_units": _d(
                "on-demand write units", "WriteRequestUnits", operation="PayPerRequestThroughput"
            ),
            "read_request_units": _d(
                "on-demand read units", "ReadRequestUnits", operation="PayPerRequestThroughput"
            ),
        },
    ),
    "Amazon CloudFront": Service(
        "AmazonCloudFront",
        {
            "gb_transferred": _d("GB sent to US viewers", "US-DataTransfer-Out-Bytes"),
            "requests": _d("HTTPS requests", "US-Requests-Tier2-HTTPS"),
        },
    ),
    "Application Load Balancer": Service(
        "AWSELB",
        {
            "hours": _d("load balancer hours", "LoadBalancerUsage", **_ALB),
            "lcu_hours": _d("LCU-hours", "LCUUsage", **_ALB),
        },
    ),
    "Network Load Balancer": Service(
        "AWSELB",
        {
            "hours": _d("load balancer hours", "LoadBalancerUsage", **_NLB),
            "lcu_hours": _d("NLCU-hours", "LCUUsage", **_NLB),
        },
    ),
    "NAT Gateway": Service(
        "AmazonEC2",
        {
            "hours": _d("gateway hours, all gateways", "NatGateway-Hours", operation="NatGateway"),
            "gb_processed": _d("GB processed", "NatGateway-Bytes", operation="NatGateway"),
        },
    ),
    "Amazon API Gateway": Service(
        "AmazonApiGateway",
        {
            "requests": _d("REST API calls", "USE1-ApiGatewayRequest"),
            "http_api_requests": _d("HTTP API calls", "USE1-ApiGatewayHttpRequest"),
        },
    ),
    "Amazon SQS": Service(
        "AWSQueueService",
        {
            "requests": _d("standard queue requests", "Requests-RBP"),
            "fifo_requests": _d("FIFO queue requests", "Requests-FIFO-RBP"),
        },
    ),
    "Amazon SNS": Service("AmazonSNS", {"requests": _d("publish requests", "Requests-Tier1")}),
    "Amazon EventBridge": Service(
        "AWSEvents",
        {"events": _d("events up to 64 KB", "USE1-Event-64K-Chunks", operation="PutEvents")},
    ),
    "AWS Step Functions": Service(
        "AmazonStates", {"state_transitions": _d("transitions", "USE1-StateTransition")}
    ),
    "Amazon Kinesis Data Streams": Service(
        "AmazonKinesis",
        {
            "shard_hours": _d("shard-hours", "Storage-ShardHour"),
            "put_payload_units": _d("25 KB payload units", "PutRequestPayloadUnits"),
        },
    ),
    "Amazon Data Firehose": Service(
        "AmazonKinesisFirehose",
        {"gb_ingested": _d("GB ingested", "USE1-BilledBytes", operation="PutRecordBatch")},
    ),
    "Amazon OpenSearch Service": Service(
        "AmazonES",
        {
            "instance_hours": _d("hours of r6g.large.search, all nodes", "ESInstance:r6g.large"),
            "storage_gb_months": _d("GB-months of gp3", "ES:GP3-Storage"),
        },
    ),
    "AWS Glue": Service("AWSGlue", {"dpu_hours": _d("DPU-hours of ETL", "USE1-ETL-DPU-Hour")}),
    "Amazon Athena": Service(
        "AmazonAthena", {"tb_scanned": _d("TB scanned", "USE1-DataScannedInTB")}
    ),
    "Amazon SageMaker": Service(
        "AmazonSageMaker",
        {
            "instance_hours": _d(
                "hours of ml.c5.large for inference, all instances", "USE1-Host:ml.c5.large"
            )
        },
    ),
    "Amazon CloudWatch": Service(
        "AmazonCloudWatch",
        {
            "logs_gb_ingested": _d("GB of logs", "DataProcessing-Bytes", operation="PutLogEvents"),
            "alarms": _d("standard alarms", "CW:AlarmMonitorUsage"),
            "custom_metrics": _d("custom metrics", "CW:MetricMonitorUsage"),
        },
    ),
    "AWS Secrets Manager": Service(
        "AWSSecretsManager", {"secrets": _d("secrets", "USE1-AWSSecretsManager-Secrets")}
    ),
    "AWS KMS": Service(
        "awskms",
        {
            "keys": _d("customer managed keys", "us-east-1-KMS-Keys"),
            "requests": _d("requests", "us-east-1-KMS-Requests"),
        },
    ),
}

ALIASES: dict[str, str] = {
    "Amazon ECS": "Amazon ECS Fargate",
    "Amazon ECS on AWS Fargate": "Amazon ECS Fargate",
    "Amazon ECS with AWS Fargate": "Amazon ECS Fargate",
    "AWS Fargate": "Amazon ECS Fargate",
    "Amazon Aurora": "Amazon Aurora PostgreSQL",
    "Amazon Aurora PostgreSQL-Compatible Edition": "Amazon Aurora PostgreSQL",
    "Amazon RDS": "Amazon RDS for PostgreSQL",
    "Amazon RDS PostgreSQL": "Amazon RDS for PostgreSQL",
    "Elastic Load Balancing": "Application Load Balancer",
    "Elastic Load Balancing (Application Load Balancer)": "Application Load Balancer",
    "AWS Application Load Balancer": "Application Load Balancer",
    "AWS NAT Gateway": "NAT Gateway",
    "Amazon VPC NAT Gateway": "NAT Gateway",
    "Amazon ElastiCache for Valkey": "Amazon ElastiCache",
    "Amazon Kinesis Data Firehose": "Amazon Data Firehose",
    "Amazon Simple Queue Service": "Amazon SQS",
    "Amazon Simple Storage Service": "Amazon S3",
    "AWS Key Management Service": "AWS KMS",
}

_BY_LOWER_NAME = {name.lower(): name for name in SERVICES} | {
    alias.lower(): name for alias, name in ALIASES.items()
}


def canonical_service(name: str) -> str | None:
    """The catalog name for a service, or None if it has no prices here."""
    return _BY_LOWER_NAME.get(name.strip().lower())


def describe_catalog() -> str:
    """The services and dimensions that can be priced, one per line, for the prompt."""
    return "\n".join(
        f"- {name}: " + "; ".join(f"{key} ({d.unit})" for key, d in service.dimensions.items())
        for name, service in SERVICES.items()
    )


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
        if not unpriced and not any(item.warnings for item in line_items):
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
        name = canonical_service(component.aws_service)
        warnings: list[str] = []
        total = Decimal("0")
        priced = False
        if name is None:
            warnings.append(f"no prices configured for '{component.aws_service}'")
        else:
            service = SERVICES[name]
            if not component.pricing_dimensions:
                warnings.append(f"no quantities given for {component.aws_service}")
            for key, quantity in component.pricing_dimensions.items():
                dimension = service.dimensions.get(key)
                if dimension is None:
                    warnings.append(f"dimension '{key}' of {component.aws_service} has no price")
                    continue
                try:
                    unit_price = self.get_unit_price(service.code, dimension.filters)
                except PricingLookupError as exc:
                    warnings.append(f"pricing lookup failed for {component.aws_service}: {exc}")
                    continue
                priced = True
                total += unit_price * Decimal(str(quantity))
        return ComponentCostLineItem(
            aws_service=component.aws_service,
            monthly_cost_usd=float(round(total, 2)) if priced else None,
            currency="USD" if priced else None,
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
        if len(set(prices)) > 1:
            raise PricingLookupError(
                f"AWS Pricing returned {len(set(prices))} different prices for {service_code}: "
                f"{filters}"
            )
        return prices[0]

    @staticmethod
    def _parse_usd_prices(response: dict[str, Any]) -> list[Decimal]:
        """One price per product: the first tier that is not free, without volume discounts."""
        prices: list[Decimal] = []
        for raw in response.get("PriceList") or []:
            try:
                product = json.loads(raw)
            except json.JSONDecodeError:
                continue
            on_demand = (product.get("terms") or {}).get("OnDemand") or {}
            for sku_terms in on_demand.values():
                tiers: list[tuple[float, Decimal]] = []
                for dimension in (sku_terms.get("priceDimensions") or {}).values():
                    usd = (dimension.get("pricePerUnit") or {}).get("USD")
                    if usd is None:
                        continue
                    try:
                        tiers.append((float(dimension.get("beginRange") or 0), Decimal(usd)))
                    except (InvalidOperation, ValueError):
                        continue
                paid = [price for _, price in sorted(tiers) if price > 0]
                if paid:
                    prices.append(paid[0])
        return prices

"""Save the AWS price list entries that app/services/pricing.py uses, for the tests.

usage: AWS_PROFILE=... uv run python -m scripts.fetch_price_fixture
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import boto3

from app.services.pricing import AWS_PRICING_REGION, SERVICES, Dimension, PricingService

OUT = Path("tests/fixtures/pricing_responses.json")
KEEP = {"usagetype", "operation", "databaseEngine", "cacheEngine", "instanceType", "location"}


def main() -> None:
    client = boto3.client("pricing", region_name=AWS_PRICING_REGION)

    def fetch(job: tuple[str, str, Dimension]) -> tuple[str, str, str, list[dict]]:
        name, key, dimension = job
        response = client.get_products(
            ServiceCode=SERVICES[name].code,
            Filters=[
                {"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in dimension.filters.items()
            ],
        )
        prices = sorted(set(PricingService._parse_usd_prices(response)))
        print(f"{'ok ' if len(prices) == 1 else 'BAD'} {name} {key}: {[str(p) for p in prices]}")
        return name, key, SERVICES[name].code, [json.loads(p) for p in response["PriceList"]]

    jobs = [(name, key, d) for name, s in SERVICES.items() for key, d in s.dimensions.items()]
    fixture: dict[str, dict[str, dict]] = {}
    with ThreadPoolExecutor(5) as pool:
        for _, _, code, products in pool.map(fetch, jobs):
            for product in products:
                attributes = product["product"]["attributes"]
                fixture.setdefault(code, {})[product["product"]["sku"]] = {
                    "product": {"attributes": {k: v for k, v in attributes.items() if k in KEEP}},
                    "publicationDate": product["publicationDate"],
                    "terms": {"OnDemand": product["terms"].get("OnDemand", {})},
                }
    data = {code: list(products.values()) for code, products in sorted(fixture.items())}
    OUT.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()

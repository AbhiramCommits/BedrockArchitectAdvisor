"""AWS pricing lookup and cost estimation service (stub)."""


class PricingService:
    """Fetches AWS pricing with TTL-based caching and builds cost estimates."""

    def estimate(self, architecture_json: dict) -> dict:
        raise NotImplementedError

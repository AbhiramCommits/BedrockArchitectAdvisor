"""Estimated Bedrock spend per run, from the Converse usage block."""

MODEL_PRICING_USD_PER_MILLION_TOKENS: dict[str, tuple[float, float]] = {
    # Global price of $2 and $10, plus 10% because "us." keeps requests in the US.
    "us.anthropic.claude-sonnet-5-5": (2.2, 11.0),
}

DEFAULT_PRICING_USD_PER_MILLION_TOKENS = (3.0, 15.0)


def estimate_bedrock_cost(model_id: str, input_tokens: int, output_tokens: int) -> float:
    """Rough cost estimate from list prices; input and output priced separately."""
    input_per_million, output_per_million = MODEL_PRICING_USD_PER_MILLION_TOKENS.get(
        model_id, DEFAULT_PRICING_USD_PER_MILLION_TOKENS
    )
    cost = (
        input_tokens / 1_000_000 * input_per_million
        + output_tokens / 1_000_000 * output_per_million
    )
    return round(cost, 6)

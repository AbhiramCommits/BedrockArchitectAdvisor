"""Amazon Bedrock client wrapper (stub)."""


class FakeBedrockClient:
    """Deterministic stand-in for local development when USE_FAKE_BEDROCK=true."""

    pass


class BedrockClient:
    """Thin wrapper around boto3 bedrock-runtime."""

    pass


def get_bedrock_client(use_fake: bool) -> FakeBedrockClient | BedrockClient:
    return FakeBedrockClient() if use_fake else BedrockClient()

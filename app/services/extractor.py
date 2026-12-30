from pydantic import ValidationError

from app.errors import ExtractionError, ToolUseNotFoundError
from app.schemas.requirements import WorkloadRequirements
from app.services.bedrock_client import (
    ConverseClient,
    build_tool_config,
    extract_tool_use_input,
    get_bedrock_client,
)

EXTRACTION_TOOL_DESCRIPTION = (
    "Record the structured workload requirements extracted from the customer description. "
    "Populate assumptions_made with every value you had to guess."
)

EXTRACTION_SYSTEM_PROMPT = (
    "You are a workload analyst for an AWS architecture advisor. "
    "Extract structured requirements from the customer's plain-language workload description. "
    "Use only information the customer actually provided. "
    "When the customer does not specify a value, choose a conservative default and record it "
    "as an assumption in assumptions_made; never invent compliance obligations, scale numbers, "
    "or budget figures silently. You must respond by calling the WorkloadRequirements tool."
)

# Without a limit, Bedrock reserves the model's maximum from the tokens-per-minute quota.
EXTRACTION_MAX_TOKENS = 8_000


def extract_requirements(
    description: str, *, client: ConverseClient | None = None
) -> WorkloadRequirements:
    """Extract structured WorkloadRequirements from a plain-language description via Bedrock."""
    client = client or get_bedrock_client()
    tool_config = build_tool_config(WorkloadRequirements, description=EXTRACTION_TOOL_DESCRIPTION)
    result = client.converse(
        messages=[{"role": "user", "content": [{"text": description}]}],
        system=[{"text": EXTRACTION_SYSTEM_PROMPT}],
        tool_config=tool_config,
        inference_config={"maxTokens": EXTRACTION_MAX_TOKENS},
    )
    try:
        raw_input = extract_tool_use_input(result.response)
    except ToolUseNotFoundError as exc:
        raise ExtractionError("model did not return structured workload requirements") from exc
    try:
        return WorkloadRequirements.model_validate(raw_input)
    except ValidationError as exc:
        raise ExtractionError(f"requirements failed schema validation: {exc.errors()}") from exc

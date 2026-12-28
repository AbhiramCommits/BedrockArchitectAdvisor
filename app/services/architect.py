from pydantic import ValidationError

from app.errors import ArchitectureError, ToolUseNotFoundError
from app.schemas.architecture import ProposedArchitecture
from app.schemas.requirements import WorkloadRequirements
from app.services.bedrock_client import (
    ConverseClient,
    build_tool_config,
    extract_tool_use_input,
    get_bedrock_client,
)
from app.services.pricing import describe_catalog

ARCHITECTURE_TOOL_DESCRIPTION = (
    "Record the proposed AWS reference architecture. wellarchitected must contain exactly one "
    "assessment for each of: operational_excellence, security, reliability, "
    "performance_efficiency, cost_optimization, sustainability."
)

ARCHITECTURE_SYSTEM_PROMPT = (
    "You are an AWS solutions architect. Propose a reference architecture for the workload "
    "described by the structured requirements in the user message. "
    "For each of the six AWS Well-Architected Framework pillars - operational excellence, "
    "security, reliability, performance efficiency, cost optimization, and sustainability - "
    "state exactly how the architecture addresses the pillar, the explicit tradeoff accepted, "
    "and the risk if the pillar is ignored. Every pillar must have a concrete assessment; "
    "never answer with 'N/A' or defer the pillar to a later phase. "
    "List rejected alternatives with reasons. "
    "You must respond by calling the ProposedArchitecture tool.\n\n"
    "Fill pricing_dimensions with the total quantity per month for the whole component, across "
    "all instances and Availability Zones. A month has 730 hours. Size it for the average load, "
    "not for the peak all month. These services can be priced; use exactly these names and "
    "dimension keys, and scale the hours up when you need more or larger instances than the "
    "size given. You may use other AWS services: leave their pricing_dimensions empty.\n"
    + describe_catalog()
)

# A full proposal takes 3,000 to 5,000 tokens; without a limit the service default can cut it.
ARCHITECTURE_MAX_TOKENS = 12_000


def propose_architecture(
    reqs: WorkloadRequirements, *, client: ConverseClient | None = None
) -> ProposedArchitecture:
    """Generate a ProposedArchitecture for the given requirements via Bedrock."""
    client = client or get_bedrock_client()
    tool_config = build_tool_config(ProposedArchitecture, description=ARCHITECTURE_TOOL_DESCRIPTION)
    result = client.converse(
        messages=[{"role": "user", "content": [{"text": reqs.model_dump_json(indent=2)}]}],
        system=[{"text": ARCHITECTURE_SYSTEM_PROMPT}],
        tool_config=tool_config,
        inference_config={"maxTokens": ARCHITECTURE_MAX_TOKENS},
    )
    if result.response.get("stopReason") == "max_tokens":
        raise ArchitectureError("the architecture proposal was cut off at the token limit")
    try:
        raw_input = extract_tool_use_input(result.response)
    except ToolUseNotFoundError as exc:
        raise ArchitectureError("model did not return a structured architecture proposal") from exc
    try:
        return ProposedArchitecture.model_validate(raw_input)
    except ValidationError as exc:
        raise ArchitectureError(f"architecture failed schema validation: {exc.errors()}") from exc

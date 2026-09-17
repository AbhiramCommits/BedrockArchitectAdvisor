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
    "Give each component realistic pricing_dimensions quantities (e.g. vcpu_hours, gb_hours) "
    "needed for a cost estimate, and list rejected alternatives with reasons. "
    "You must respond by calling the ProposedArchitecture tool."
)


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
    )
    try:
        raw_input = extract_tool_use_input(result.response)
    except ToolUseNotFoundError as exc:
        raise ArchitectureError("model did not return a structured architecture proposal") from exc
    try:
        return ProposedArchitecture.model_validate(raw_input)
    except ValidationError as exc:
        raise ArchitectureError(f"architecture failed schema validation: {exc.errors()}") from exc

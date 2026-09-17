import json
import logging

from app.errors import BedrockConverseError
from app.schemas.architecture import Pillar, ProposedArchitecture
from app.schemas.pricing import CostEstimate
from app.schemas.requirements import WorkloadRequirements
from app.services.bedrock_client import ConverseClient, extract_text, get_bedrock_client

logger = logging.getLogger(__name__)

PILLAR_TITLES: dict[Pillar, str] = {
    Pillar.OPERATIONAL_EXCELLENCE: "Operational Excellence",
    Pillar.SECURITY: "Security",
    Pillar.RELIABILITY: "Reliability",
    Pillar.PERFORMANCE_EFFICIENCY: "Performance Efficiency",
    Pillar.COST_OPTIMIZATION: "Cost Optimization",
    Pillar.SUSTAINABILITY: "Sustainability",
}

EXECUTIVE_SUMMARY_SYSTEM_PROMPT = (
    "You are an executive communications specialist for an AWS architecture advisory "
    "service. Write an executive summary of at most 200 words for the proposed "
    "architecture described in the user message. The first paragraph must not mention "
    "any AWS service names. State the business outcome, the estimated monthly cost, and "
    "the single biggest risk in plain English. Avoid jargon and acronyms, and do not dump "
    "bullet points. Write flowing prose in two or three short paragraphs."
)

EXECUTIVE_SUMMARY_MAX_TOKENS = 500
EXECUTIVE_SUMMARY_WORD_LIMIT = 200


def render_technical_writeup(
    reqs: WorkloadRequirements, arch: ProposedArchitecture, cost: CostEstimate
) -> str:
    """Deterministic Markdown technical writeup; no LLM call involved."""
    cost_by_service = {item.aws_service: item for item in cost.line_items}
    lines: list[str] = [f"# Technical Writeup: {reqs.workload_name}", ""]

    lines += ["## Workload Requirements", ""]
    lines.append(f"- **Type**: {reqs.workload_type.value}")
    lines.append(f"- **Peak load**: {reqs.peak_requests_per_second:g} requests/second")
    lines.append(f"- **Monthly data volume**: {reqs.monthly_data_volume_gb:g} GB")
    lines.append(f"- **Data sensitivity**: {reqs.data_sensitivity.value}")
    frameworks = ", ".join(reqs.compliance_frameworks) or "none"
    lines.append(f"- **Compliance frameworks**: {frameworks}")
    lines.append(f"- **Availability target**: {reqs.availability_target.value}")
    budget = (
        f"${reqs.monthly_budget_usd:,.2f}" if reqs.monthly_budget_usd is not None else "not stated"
    )
    lines.append(f"- **Monthly budget**: {budget}")
    lines.append(f"- **Stateful**: {'yes' if reqs.stateful else 'no'}")
    latency = (
        f"{reqs.latency_sensitivity_ms} ms"
        if reqs.latency_sensitivity_ms is not None
        else "not stated"
    )
    lines.append(f"- **Latency sensitivity**: {latency}")
    lines.append("")

    lines += ["## Assumptions Made", ""]
    if reqs.assumptions_made:
        lines += [f"- {assumption}" for assumption in reqs.assumptions_made]
    else:
        lines.append("- None")
    lines.append("")

    lines += ["## Architecture Overview", "", arch.summary, ""]

    lines += [
        "## Components",
        "",
        "| AWS Service | Role | Justification | Pricing Dimensions | Est. Monthly Cost |",
        "| --- | --- | --- | --- | --- |",
    ]
    for component in arch.components:
        item = cost_by_service.get(component.aws_service)
        cost_cell = (
            f"${item.monthly_cost_usd:,.2f}"
            if item is not None and item.monthly_cost_usd is not None
            else "unpriced"
        )
        dimensions = ", ".join(
            f"`{key}={value:g}`" for key, value in component.pricing_dimensions.items()
        )
        lines.append(
            f"| {component.aws_service} | {component.role_in_architecture} | "
            f"{component.justification} | {dimensions} | {cost_cell} |"
        )
    lines.append("")

    lines += ["## Rejected Alternatives", ""]
    for component in arch.components:
        alternatives = ", ".join(component.rejected_alternatives) or "none"
        lines.append(f"- **{component.aws_service}**: {alternatives}")
    lines.append("")

    lines += ["## Well-Architected Tradeoffs", ""]
    for pillar in Pillar:
        assessment = arch.wellarchitected[pillar]
        lines += [
            f"### {PILLAR_TITLES[pillar]}",
            "",
            f"- **How addressed**: {assessment.how_addressed}",
            f"- **Tradeoff accepted**: {assessment.tradeoff_accepted}",
            f"- **Risk if ignored**: {assessment.risk_if_ignored}",
            "",
        ]

    lines += ["## Cost Breakdown", ""]
    lines += ["| Component | Monthly Cost (USD) |", "| --- | --- |"]
    for component in arch.components:
        item = cost_by_service.get(component.aws_service)
        amount = (
            f"{item.monthly_cost_usd:,.2f}"
            if item is not None and item.monthly_cost_usd is not None
            else "unpriced"
        )
        lines.append(f"| {component.aws_service} | {amount} |")
    lines.append("")
    total = f"${cost.total_monthly_usd:,.2f}" if cost.total_monthly_usd is not None else "unpriced"
    lines += [
        f"- **Total**: {total}",
        f"- **Currency**: {cost.currency or 'n/a'}",
        f"- **Confidence**: {cost.confidence.value}",
    ]
    if cost.unpriced_components:
        lines.append(f"- **Unpriced components**: {', '.join(cost.unpriced_components)}")
    return "\n".join(lines)


def render_executive_summary(
    reqs: WorkloadRequirements,
    arch: ProposedArchitecture,
    cost: CostEstimate,
    *,
    client: ConverseClient | None = None,
) -> str:
    """One Bedrock call producing a plain-English, jargon-free executive summary."""
    client = client or get_bedrock_client()
    total = (
        f"${cost.total_monthly_usd:,.2f}" if cost.total_monthly_usd is not None else "not estimated"
    )
    payload = {
        "workload_name": reqs.workload_name,
        "workload_type": reqs.workload_type.value,
        "architecture_summary": arch.summary,
        "estimated_monthly_cost": total,
        "monthly_budget_usd": reqs.monthly_budget_usd,
        "pillar_risks": {
            pillar.value: assessment.risk_if_ignored
            for pillar, assessment in arch.wellarchitected.items()
        },
    }
    result = client.converse(
        messages=[{"role": "user", "content": [{"text": json.dumps(payload)}]}],
        system=[{"text": EXECUTIVE_SUMMARY_SYSTEM_PROMPT}],
        inference_config={"maxTokens": EXECUTIVE_SUMMARY_MAX_TOKENS, "temperature": 0.3},
    )
    text = extract_text(result.response)
    if not text:
        raise BedrockConverseError("executive summary generation returned an empty response")
    word_count = len(text.split())
    if word_count > EXECUTIVE_SUMMARY_WORD_LIMIT:
        logger.warning(
            "executive summary exceeded the word limit",
            extra={"word_count": word_count, "limit": EXECUTIVE_SUMMARY_WORD_LIMIT},
        )
    return text

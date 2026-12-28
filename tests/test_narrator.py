import pytest

from app.errors import BedrockConverseError
from app.schemas.architecture import ProposedArchitecture
from app.schemas.pricing import ComponentCostLineItem, CostConfidence, CostEstimate
from app.schemas.requirements import WorkloadRequirements
from app.services.fake_bedrock import CANNED_ARCHITECTURE, FakeBedrockConverseClient
from app.services.narrator import (
    EXECUTIVE_SUMMARY_MAX_TOKENS,
    render_executive_summary,
    render_technical_writeup,
)


def _reqs() -> WorkloadRequirements:
    return WorkloadRequirements(
        workload_name="fake-customer-portal",
        workload_type="web_app",
        peak_requests_per_second=250.0,
        monthly_data_volume_gb=1200.0,
        data_sensitivity="internal",
        compliance_frameworks=["SOC 2"],
        availability_target="multi_az",
        monthly_budget_usd=5000.0,
        stateful=True,
        latency_sensitivity_ms=200,
        assumptions_made=["assumed read-heavy traffic"],
    )


def _arch() -> ProposedArchitecture:
    return ProposedArchitecture.model_validate(CANNED_ARCHITECTURE)


def _cost() -> CostEstimate:
    return CostEstimate(
        line_items=[
            ComponentCostLineItem(
                aws_service="Amazon ECS Fargate", monthly_cost_usd=35.55, currency="USD"
            ),
            ComponentCostLineItem(
                aws_service="Amazon Aurora PostgreSQL", monthly_cost_usd=207.20, currency="USD"
            ),
        ],
        total_monthly_usd=242.75,
        currency="USD",
        confidence=CostConfidence.HIGH,
        unpriced_components=[],
    )


def test_technical_writeup_renders_deterministic_markdown() -> None:
    text = render_technical_writeup(_reqs(), _arch(), _cost())
    assert "## Components" in text
    assert "| Amazon ECS Fargate |" in text
    assert "### Operational Excellence" in text
    assert "### Sustainability" in text
    assert "Tradeoff accepted" in text
    assert "$242.75" in text
    assert "$35.55" in text


def test_technical_writeup_marks_unpriced_components() -> None:
    cost = _cost()
    cost.line_items[0].monthly_cost_usd = None
    text = render_technical_writeup(_reqs(), _arch(), cost)
    assert "unpriced" in text


def test_executive_summary_uses_one_bedrock_call() -> None:
    fake = FakeBedrockConverseClient(canned_text="Plain English summary of the outcome.")
    text = render_executive_summary(_reqs(), _arch(), _cost(), client=fake)
    assert text == "Plain English summary of the outcome."
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["tool_config"] is None
    assert call["inference_config"]["maxTokens"] == EXECUTIVE_SUMMARY_MAX_TOKENS
    assert "200 words" in call["system"][0]["text"]
    assert "must not mention any AWS service names" in call["system"][0]["text"]


def test_executive_summary_prompt_forbids_jargon_and_bullets() -> None:
    fake = FakeBedrockConverseClient()
    render_executive_summary(_reqs(), _arch(), _cost(), client=fake)
    system_text = fake.calls[0]["system"][0]["text"]
    assert "jargon" in system_text
    assert "bullet points" in system_text
    assert "plain English" in system_text


def test_executive_summary_word_limit_violation_logs_warning(caplog) -> None:
    fake = FakeBedrockConverseClient(canned_text=" ".join(["word"] * 220))
    with caplog.at_level("WARNING", logger="app.services.narrator"):
        text = render_executive_summary(_reqs(), _arch(), _cost(), client=fake)
    assert len(text.split()) == 220
    assert any("word limit" in record.message for record in caplog.records)


def test_executive_summary_empty_response_raises() -> None:
    fake = FakeBedrockConverseClient()
    fake.set_canned_text("")
    with pytest.raises(BedrockConverseError):
        render_executive_summary(_reqs(), _arch(), _cost(), client=fake)

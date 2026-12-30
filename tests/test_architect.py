from copy import deepcopy

import pytest

from app.errors import ArchitectureError
from app.schemas.architecture import Pillar, ProposedArchitecture
from app.schemas.requirements import WorkloadRequirements
from app.services.architect import ARCHITECTURE_MAX_TOKENS, propose_architecture
from app.services.fake_bedrock import CANNED_ARCHITECTURE, FakeBedrockConverseClient


def _reqs() -> WorkloadRequirements:
    return WorkloadRequirements(
        workload_name="portal",
        workload_type="web_app",
        peak_requests_per_second=250.0,
        monthly_data_volume_gb=1200.0,
        data_sensitivity="internal",
        compliance_frameworks=["SOC 2"],
        availability_target="multi_az",
        stateful=True,
        latency_sensitivity_ms=200,
        assumptions_made=[],
    )


def test_propose_architecture_returns_validated_model() -> None:
    fake = FakeBedrockConverseClient()
    arch = propose_architecture(_reqs(), client=fake)
    assert isinstance(arch, ProposedArchitecture)
    assert arch.components
    assert arch.components[0].pricing_dimensions
    assert set(arch.wellarchitected) == set(Pillar)
    assert all(a.tradeoff_accepted for a in arch.wellarchitected.values())


def test_propose_architecture_raises_typed_error_on_missing_pillar() -> None:
    canned = deepcopy(CANNED_ARCHITECTURE)
    canned["wellarchitected"].pop("security")
    fake = FakeBedrockConverseClient(canned_inputs={"ProposedArchitecture": canned})
    with pytest.raises(ArchitectureError):
        propose_architecture(_reqs(), client=fake)


def test_propose_architecture_raises_typed_error_on_invalid_payload() -> None:
    fake = FakeBedrockConverseClient(
        canned_inputs={"ProposedArchitecture": {"summary": "missing everything else"}}
    )
    with pytest.raises(ArchitectureError):
        propose_architecture(_reqs(), client=fake)


def test_propose_architecture_raises_typed_error_when_tool_refused() -> None:
    fake = FakeBedrockConverseClient(canned_inputs={"ProposedArchitecture": None})
    with pytest.raises(ArchitectureError):
        propose_architecture(_reqs(), client=fake)


def test_prompt_lists_the_services_that_can_be_priced() -> None:
    fake = FakeBedrockConverseClient()
    propose_architecture(_reqs(), client=fake)
    assert "- NAT Gateway: hours" in fake.calls[0]["system"][0]["text"]
    assert fake.calls[0]["inference_config"] == {"maxTokens": ARCHITECTURE_MAX_TOKENS}


def test_cut_off_proposal_is_reported_as_such() -> None:
    class CutOff(FakeBedrockConverseClient):
        def converse(self, **kwargs):
            result = super().converse(**kwargs)
            result.response["stopReason"] = "max_tokens"
            return result

    with pytest.raises(ArchitectureError, match="cut off"):
        propose_architecture(_reqs(), client=CutOff())

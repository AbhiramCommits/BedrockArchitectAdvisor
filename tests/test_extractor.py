import pytest

from app.errors import ExtractionError
from app.schemas.requirements import (
    AvailabilityTarget,
    DataSensitivity,
    WorkloadRequirements,
    WorkloadType,
)
from app.services.extractor import extract_requirements
from app.services.fake_bedrock import FakeBedrockConverseClient

DESCRIPTION = "A customer portal for 250 requests per second with user accounts and reports."


def test_extract_requirements_returns_validated_model() -> None:
    fake = FakeBedrockConverseClient()
    reqs = extract_requirements(DESCRIPTION, client=fake)
    assert isinstance(reqs, WorkloadRequirements)
    assert reqs.workload_type is WorkloadType.WEB_APP
    assert reqs.data_sensitivity is DataSensitivity.INTERNAL
    assert reqs.availability_target is AvailabilityTarget.MULTI_AZ
    assert reqs.peak_requests_per_second == 250.0
    assert reqs.assumptions_made


def test_extract_requirements_raises_typed_error_on_invalid_payload() -> None:
    fake = FakeBedrockConverseClient(
        canned_inputs={
            "WorkloadRequirements": {
                "workload_name": "broken",
                "workload_type": "spaceship",
            }
        }
    )
    with pytest.raises(ExtractionError):
        extract_requirements(DESCRIPTION, client=fake)


def test_extract_requirements_raises_typed_error_when_tool_refused() -> None:
    fake = FakeBedrockConverseClient(canned_inputs={"WorkloadRequirements": None})
    with pytest.raises(ExtractionError):
        extract_requirements(DESCRIPTION, client=fake)


def test_extract_requirements_raises_on_non_dict_tool_input() -> None:
    fake = FakeBedrockConverseClient(canned_inputs={"WorkloadRequirements": []})
    with pytest.raises(ExtractionError):
        extract_requirements(DESCRIPTION, client=fake)

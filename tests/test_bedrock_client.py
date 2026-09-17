import pytest
from botocore.exceptions import ClientError

from app.config import Settings
from app.errors import ToolUseNotFoundError
from app.schemas.requirements import WorkloadRequirements
from app.services.bedrock_client import (
    BedrockConverseClient,
    build_tool_config,
    extract_tool_use_input,
    get_bedrock_client,
)


def _settings() -> Settings:
    return Settings(aws_region="us-east-1", bedrock_model_id="test-model")


def _throttle_exc() -> ClientError:
    return ClientError(
        {"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "Converse"
    )


def _ok_response() -> dict:
    return {
        "output": {"message": {"role": "assistant", "content": []}},
        "stopReason": "end_turn",
        "usage": {"inputTokens": 10, "outputTokens": 20},
    }


def test_retries_throttling_with_backoff_up_to_max_attempts(monkeypatch) -> None:
    client = BedrockConverseClient(_settings(), max_attempts=5, base_delay_seconds=0.001)
    calls: dict[str, int] = {"count": 0}

    def flaky(**kwargs):
        calls["count"] += 1
        if calls["count"] < 5:
            raise _throttle_exc()
        return _ok_response()

    monkeypatch.setattr(client._client, "converse", flaky)
    result = client.converse(messages=[], system=[], tool_config={})
    assert calls["count"] == 5
    assert result.input_tokens == 10
    assert result.output_tokens == 20


def test_non_throttling_errors_propagate_immediately(monkeypatch) -> None:
    client = BedrockConverseClient(_settings(), base_delay_seconds=0.001)
    calls: dict[str, int] = {"count": 0}

    def denied(**kwargs):
        calls["count"] += 1
        raise ClientError(
            {"Error": {"Code": "AccessDeniedException", "Message": "denied"}}, "Converse"
        )

    monkeypatch.setattr(client._client, "converse", denied)
    with pytest.raises(ClientError):
        client.converse(messages=[], system=[], tool_config={})
    assert calls["count"] == 1


def test_build_tool_config_forces_tool_with_model_schema() -> None:
    config = build_tool_config(WorkloadRequirements, description="extract requirements")
    assert config["toolChoice"] == {"tool": {"name": "WorkloadRequirements"}}
    tool_spec = config["tools"][0]["toolSpec"]
    assert tool_spec["name"] == "WorkloadRequirements"
    schema = tool_spec["inputSchema"]["json"]
    assert schema["title"] == "WorkloadRequirements"
    assert "workload_type" in schema["properties"]


def test_extract_tool_use_input_raises_when_no_tool_use() -> None:
    response = {
        "output": {"message": {"role": "assistant", "content": [{"text": "prose only"}]}},
        "stopReason": "end_turn",
    }
    with pytest.raises(ToolUseNotFoundError):
        extract_tool_use_input(response)


def test_extract_tool_use_input_returns_tool_input() -> None:
    response = {
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "toolUse": {
                            "toolUseId": "abc",
                            "name": "WorkloadRequirements",
                            "input": {"workload_name": "x"},
                        }
                    }
                ],
            }
        },
        "stopReason": "tool_use",
    }
    assert extract_tool_use_input(response) == {"workload_name": "x"}


def test_get_bedrock_client_returns_fake_when_flag_set() -> None:
    from app.services.fake_bedrock import FakeBedrockConverseClient

    client = get_bedrock_client(Settings(use_fake_bedrock=True))
    assert isinstance(client, FakeBedrockConverseClient)


def test_get_bedrock_client_returns_real_client_when_flag_off() -> None:
    client = get_bedrock_client(Settings(use_fake_bedrock=False))
    assert isinstance(client, BedrockConverseClient)
    assert client.model_id == Settings().bedrock_model_id

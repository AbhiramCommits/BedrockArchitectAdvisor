import logging
import random
import time
from dataclasses import dataclass
from typing import Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.errors import BedrockConverseError, ToolUseNotFoundError
from app.middleware import get_request_id

logger = logging.getLogger(__name__)

RETRYABLE_ERROR_CODES = frozenset(
    {
        "ThrottlingException",
        "ServiceUnavailableException",
        "InternalServerException",
        "ModelNotReadyException",
    }
)
# A long proposal can take more than botocore's default of 60 seconds.
READ_TIMEOUT_SECONDS = 300
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_BASE_DELAY_SECONDS = 0.5


@dataclass(frozen=True)
class ConverseResult:
    """Outcome of a single Converse call with latency and token usage captured."""

    response: dict[str, Any]
    latency_ms: float
    input_tokens: int
    output_tokens: int


class ConverseClient(Protocol):
    def converse(
        self,
        *,
        messages: list[dict[str, Any]],
        system: list[dict[str, str]],
        tool_config: dict[str, Any] | None = None,
        inference_config: dict[str, Any] | None = None,
    ) -> ConverseResult: ...


class MeteredConverseClient:
    """Aggregates latency and token usage across every Converse call it wraps."""

    def __init__(self, inner: ConverseClient) -> None:
        self._inner = inner
        self.calls = 0
        self.total_latency_ms = 0.0
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    def converse(
        self,
        *,
        messages: list[dict[str, Any]],
        system: list[dict[str, str]],
        tool_config: dict[str, Any] | None = None,
        inference_config: dict[str, Any] | None = None,
    ) -> ConverseResult:
        result = self._inner.converse(
            messages=messages,
            system=system,
            tool_config=tool_config,
            inference_config=inference_config,
        )
        self.calls += 1
        self.total_latency_ms += result.latency_ms
        self.total_input_tokens += result.input_tokens
        self.total_output_tokens += result.output_tokens
        return result


class BedrockConverseClient:
    """Shared boto3 bedrock-runtime client with retry, latency, and token accounting."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        base_delay_seconds: float = DEFAULT_BASE_DELAY_SECONDS,
    ) -> None:
        settings = settings or get_settings()
        self.model_id = settings.bedrock_model_id
        self.max_attempts = max_attempts
        self.base_delay_seconds = base_delay_seconds
        self._client = boto3.client(
            "bedrock-runtime",
            region_name=settings.aws_region,
            config=Config(retries={"max_attempts": 0}, read_timeout=READ_TIMEOUT_SECONDS),
        )

    def converse(
        self,
        *,
        messages: list[dict[str, Any]],
        system: list[dict[str, str]],
        tool_config: dict[str, Any] | None = None,
        inference_config: dict[str, Any] | None = None,
    ) -> ConverseResult:
        for attempt in range(1, self.max_attempts + 1):
            started = time.perf_counter()
            try:
                response = self._invoke_converse(
                    messages=messages,
                    system=system,
                    tool_config=tool_config,
                    inference_config=inference_config,
                )
            except ClientError as exc:
                if self._is_retryable(exc) and attempt < self.max_attempts:
                    delay = self._backoff_seconds(attempt)
                    logger.warning(
                        "bedrock converse failed; retrying",
                        extra={
                            "model_id": self.model_id,
                            "attempt": attempt,
                            "retry_delay_seconds": round(delay, 3),
                        },
                    )
                    time.sleep(delay)
                    continue
                raise
            latency_ms = round((time.perf_counter() - started) * 1000, 3)
            result = self._to_result(response, latency_ms=latency_ms)
            logger.info(
                "bedrock converse completed",
                extra={
                    "request_id": get_request_id(),
                    "model_id": self.model_id,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                    "latency_ms": result.latency_ms,
                },
            )
            return result
        raise BedrockConverseError(
            f"bedrock converse failed after {self.max_attempts} attempts for model {self.model_id}"
        )

    def _invoke_converse(
        self,
        *,
        messages: list[dict[str, Any]],
        system: list[dict[str, str]],
        tool_config: dict[str, Any] | None,
        inference_config: dict[str, Any] | None,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "modelId": self.model_id,
            "messages": messages,
            "system": system,
        }
        if tool_config is not None:
            kwargs["toolConfig"] = tool_config
        if inference_config is not None:
            kwargs["inferenceConfig"] = inference_config
        return self._client.converse(**kwargs)

    @staticmethod
    def _is_retryable(exc: ClientError) -> bool:
        return exc.response.get("Error", {}).get("Code") in RETRYABLE_ERROR_CODES

    def _backoff_seconds(self, attempt: int) -> float:
        return self.base_delay_seconds * (2 ** (attempt - 1)) * random.uniform(0.5, 1.5)

    @staticmethod
    def _to_result(response: dict[str, Any], *, latency_ms: float) -> ConverseResult:
        usage = response.get("usage") or {}
        return ConverseResult(
            response=response,
            latency_ms=latency_ms,
            input_tokens=usage.get("inputTokens", 0),
            output_tokens=usage.get("outputTokens", 0),
        )


def build_tool_config(model_cls: type[BaseModel], *, description: str) -> dict[str, Any]:
    """Build a toolConfig that offers one tool, shaped like this Pydantic model.

    Claude Sonnet 5.5 rejects a forced tool choice, so the system prompt asks for the call and
    extract_tool_use_input fails when the model answers in prose instead.
    """
    tool_name = model_cls.__name__
    return {
        "tools": [
            {
                "toolSpec": {
                    "name": tool_name,
                    "description": description,
                    "inputSchema": {"json": model_cls.model_json_schema()},
                }
            }
        ],
        "toolChoice": {"auto": {}},
    }


def extract_tool_use_input(response: dict[str, Any]) -> dict[str, Any]:
    """Return the input of the first toolUse block in a Converse response."""
    message = (response.get("output") or {}).get("message") or {}
    for content_block in message.get("content") or []:
        tool_use = content_block.get("toolUse")
        if tool_use is not None:
            return tool_use.get("input") or {}
    raise ToolUseNotFoundError("converse response contained no toolUse block")


def extract_text(response: dict[str, Any]) -> str:
    """Return the concatenated text blocks of a Converse response."""
    message = (response.get("output") or {}).get("message") or {}
    parts = [block.get("text", "") for block in message.get("content") or [] if "text" in block]
    return "".join(parts).strip()


def get_bedrock_client(settings: Settings | None = None) -> ConverseClient:
    """Return the fake client when USE_FAKE_BEDROCK is true, otherwise the real one."""
    settings = settings or get_settings()
    if settings.use_fake_bedrock:
        from app.services.fake_bedrock import FakeBedrockConverseClient

        return FakeBedrockConverseClient()
    return BedrockConverseClient(settings)

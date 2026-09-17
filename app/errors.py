from fastapi import Request
from fastapi.responses import JSONResponse


class AdvisorError(Exception):
    """Base class for all bedrock-architect-advisor service errors."""


class BedrockConverseError(AdvisorError):
    """Raised when a Bedrock Converse call fails or exhausts its retries."""


class ToolUseNotFoundError(AdvisorError):
    """Raised when a Converse response contains no toolUse block."""


class ExtractionError(AdvisorError):
    """Raised when requirement extraction fails or fails schema validation."""


class ArchitectureError(AdvisorError):
    """Raised when architecture generation fails or fails schema validation."""


class PricingLookupError(AdvisorError):
    """Raised when an AWS Pricing API lookup fails or returns nothing usable."""


_PROBLEM_TYPES: dict[type[AdvisorError], tuple[str, int]] = {
    ExtractionError: (
        "https://bedrock-architect-advisor.example/probs/requirement-extraction-failed",
        502,
    ),
    ArchitectureError: (
        "https://bedrock-architect-advisor.example/probs/architecture-generation-failed",
        502,
    ),
    BedrockConverseError: (
        "https://bedrock-architect-advisor.example/probs/bedrock-converse-failed",
        502,
    ),
    PricingLookupError: (
        "https://bedrock-architect-advisor.example/probs/pricing-lookup-failed",
        502,
    ),
}

_DEFAULT_PROBLEM = ("https://bedrock-architect-advisor.example/probs/upstream-error", 502)


def advisor_problem_handler(request: Request, exc: AdvisorError) -> JSONResponse:
    """Map domain errors to RFC 7807 problem+json responses."""
    problem_type, status = _PROBLEM_TYPES.get(type(exc), _DEFAULT_PROBLEM)
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={
            "type": problem_type,
            "title": type(exc).__name__,
            "status": status,
            "detail": str(exc),
            "instance": str(request.url.path),
        },
    )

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

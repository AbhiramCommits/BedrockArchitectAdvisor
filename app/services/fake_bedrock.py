import copy
from typing import Any

from app.services.bedrock_client import ConverseResult

CANNED_WORKLOAD_REQUIREMENTS: dict[str, Any] = {
    "workload_name": "fake-customer-portal",
    "workload_type": "web_app",
    "peak_requests_per_second": 250.0,
    "monthly_data_volume_gb": 1200.0,
    "data_sensitivity": "internal",
    "compliance_frameworks": ["SOC 2"],
    "availability_target": "multi_az",
    "monthly_budget_usd": 5000.0,
    "stateful": True,
    "latency_sensitivity_ms": 200,
    "assumptions_made": [
        "assumed read-heavy traffic with a 10:1 read/write ratio",
        "assumed the budget excludes data transfer costs",
    ],
}

CANNED_ARCHITECTURE: dict[str, Any] = {
    "summary": (
        "A multi-AZ web application served by Amazon ECS Fargate behind an Application "
        "Load Balancer, with Amazon Aurora PostgreSQL for state and CloudFront for "
        "static assets."
    ),
    "components": [
        {
            "aws_service": "Amazon ECS Fargate",
            "role_in_architecture": "Runs the containerized application tier across two AZs.",
            "justification": (
                "Serverless compute removes node management while keeping container portability."
            ),
            "pricing_dimensions": {"vcpu_hours": 720.0, "gb_hours": 1440.0},
            "rejected_alternatives": ["EC2 Auto Scaling", "Lambda"],
        },
        {
            "aws_service": "Amazon Aurora PostgreSQL",
            "role_in_architecture": "Durable stateful storage for customer data.",
            "justification": (
                "Managed PostgreSQL with multi-AZ replication and point-in-time recovery."
            ),
            "pricing_dimensions": {"instance_hours": 720.0, "storage_gb_months": 200.0},
            "rejected_alternatives": ["DynamoDB", "RDS for MySQL"],
        },
    ],
    "wellarchitected": {
        "operational_excellence": {
            "how_addressed": (
                "Infrastructure-as-code deployments with CloudWatch alarms and runbooks."
            ),
            "tradeoff_accepted": (
                "Accepting ops overhead of custom dashboards instead of a managed APM product."
            ),
            "risk_if_ignored": "Manual changes and unmonitored failures erode availability.",
        },
        "security": {
            "how_addressed": (
                "VPC isolation, least-privilege IAM, and encryption at rest and in transit."
            ),
            "tradeoff_accepted": (
                "Latency cost of TLS termination at the load balancer rather than at the backend."
            ),
            "risk_if_ignored": "Data exposure and compliance violations for SOC 2.",
        },
        "reliability": {
            "how_addressed": "Multi-AZ deployment with health checks and automated failover.",
            "tradeoff_accepted": "Paying for redundant capacity in a second AZ.",
            "risk_if_ignored": "Single-AZ outage takes the whole workload down.",
        },
        "performance_efficiency": {
            "how_addressed": "Right-sized Fargate tasks with autoscaling on request rate.",
            "tradeoff_accepted": (
                "Slightly larger tasks to absorb burst traffic instead of aggressive scale-in."
            ),
            "risk_if_ignored": "Latency spikes during traffic bursts.",
        },
        "cost_optimization": {
            "how_addressed": (
                "Serverless scaling plus Aurora storage autoscaling to match spend to load."
            ),
            "tradeoff_accepted": (
                "Higher unit cost per vCPU-hour vs reserved EC2 to preserve elasticity."
            ),
            "risk_if_ignored": "Unbounded spend during traffic spikes.",
        },
        "sustainability": {
            "how_addressed": (
                "Fargate bin-packing and scale-to-zero off-peak policies reduce idle energy."
            ),
            "tradeoff_accepted": "Slightly slower cold starts when scaling from zero.",
            "risk_if_ignored": "Idle compute wastes energy and budget.",
        },
    },
}

DEFAULT_CANNED_INPUTS: dict[str, dict[str, Any] | None] = {
    "WorkloadRequirements": CANNED_WORKLOAD_REQUIREMENTS,
    "ProposedArchitecture": CANNED_ARCHITECTURE,
}

DEFAULT_CANNED_EXECUTIVE_SUMMARY = (
    "This engagement delivers a resilient customer portal that stays available during "
    "traffic spikes while keeping internal data protected. The design removes most "
    "infrastructure chores from your team, so engineers can focus on product features "
    "instead of servers. The estimated monthly cost is $242.75, covering compute, "
    "storage, and network capacity. The biggest risk is that costs could grow with "
    "traffic if scaling policies are not reviewed regularly, so we recommend a monthly "
    "cost review to keep spending predictable."
)


class FakeBedrockConverseClient:
    """Deterministic in-memory Converse stand-in; needs no AWS credentials."""

    def __init__(
        self,
        *,
        canned_inputs: dict[str, dict[str, Any] | None] | None = None,
        canned_text: str | None = None,
        latency_ms: float = 5.0,
        input_tokens: int = 96,
        output_tokens: int = 48,
    ) -> None:
        self._canned_inputs = copy.deepcopy(
            canned_inputs if canned_inputs is not None else DEFAULT_CANNED_INPUTS
        )
        self._canned_text = canned_text or DEFAULT_CANNED_EXECUTIVE_SUMMARY
        self.latency_ms = latency_ms
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.calls: list[dict[str, Any]] = []

    def set_canned_input(self, tool_name: str, payload: dict[str, Any] | None) -> None:
        """Override (or disable, with None) the canned tool input for a tool name."""
        self._canned_inputs[tool_name] = copy.deepcopy(payload)

    def set_canned_text(self, text: str) -> None:
        """Override the canned plain-text response used for non-tool calls."""
        self._canned_text = text

    def converse(
        self,
        *,
        messages: list[dict[str, Any]],
        system: list[dict[str, str]],
        tool_config: dict[str, Any] | None = None,
        inference_config: dict[str, Any] | None = None,
    ) -> ConverseResult:
        self.calls.append(
            {
                "messages": copy.deepcopy(messages),
                "system": copy.deepcopy(system),
                "tool_config": copy.deepcopy(tool_config),
                "inference_config": copy.deepcopy(inference_config),
            }
        )
        if tool_config is None:
            response: dict[str, Any] = {
                "output": {
                    "message": {
                        "role": "assistant",
                        "content": [{"text": self._canned_text}],
                    }
                },
                "stopReason": "end_turn",
            }
        else:
            tool_name = tool_config["tools"][0]["toolSpec"]["name"]
            canned = self._canned_inputs.get(tool_name)
            if canned is None:
                response = {
                    "output": {
                        "message": {
                            "role": "assistant",
                            "content": [{"text": "I cannot call this tool."}],
                        }
                    },
                    "stopReason": "end_turn",
                }
            else:
                response = {
                    "output": {
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "toolUse": {
                                        "toolUseId": f"fake-tooluse-{tool_name}",
                                        "name": tool_name,
                                        "input": copy.deepcopy(canned),
                                    }
                                }
                            ],
                        }
                    },
                    "stopReason": "tool_use",
                }
        response["usage"] = {"inputTokens": self.input_tokens, "outputTokens": self.output_tokens}
        return ConverseResult(
            response=response,
            latency_ms=self.latency_ms,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
        )

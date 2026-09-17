import threading
from dataclasses import dataclass, field

HELP = {
    "runs": "Total advisory runs processed.",
    "failures": "Total advisory runs that failed.",
    "input_tokens": "Total Bedrock input tokens consumed.",
    "output_tokens": "Total Bedrock output tokens produced.",
    "cost_usd": "Estimated Bedrock spend in USD across all runs.",
}


@dataclass
class MetricsRegistry:
    """Small in-process Prometheus counter registry."""

    _lock: threading.Lock = field(default_factory=threading.Lock)
    runs_total: int = 0
    failures_total: int = 0
    input_tokens_total: int = 0
    output_tokens_total: int = 0
    bedrock_cost_usd_total: float = 0.0

    def record_run(self, *, input_tokens: int, output_tokens: int, bedrock_cost_usd: float) -> None:
        with self._lock:
            self.runs_total += 1
            self.input_tokens_total += input_tokens
            self.output_tokens_total += output_tokens
            self.bedrock_cost_usd_total += bedrock_cost_usd

    def record_failure(self) -> None:
        with self._lock:
            self.failures_total += 1

    def render(self) -> str:
        with self._lock:
            values = {
                "runs": self.runs_total,
                "failures": self.failures_total,
                "input_tokens": self.input_tokens_total,
                "output_tokens": self.output_tokens_total,
                "cost_usd": self.bedrock_cost_usd_total,
            }
        lines: list[str] = []
        for name, value in values.items():
            metric = f"bedrock_advisor_{name}_total"
            lines.append(f"# HELP {metric} {HELP[name]}")
            lines.append(f"# TYPE {metric} counter")
            lines.append(f"{metric} {value}")
        return "\n".join(lines) + "\n"


REGISTRY = MetricsRegistry()

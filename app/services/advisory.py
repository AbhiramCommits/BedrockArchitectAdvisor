"""Advisory orchestration service (stub)."""


class AdvisoryService:
    """Coordinates Bedrock generation, pricing, and persistence for one advisory run."""

    def create_run(self, raw_workload_description: str) -> None:
        raise NotImplementedError

    def generate_proposal(self, run_id: str) -> None:
        raise NotImplementedError

from fastapi import FastAPI

from app.errors import AdvisorError, advisor_problem_handler
from app.routers import advisory


def create_app() -> FastAPI:
    app = FastAPI(
        title="Bedrock Architect Advisor",
        description=(
            "Turns a plain-language workload description into a proposed AWS reference "
            "architecture with cost estimates and Well-Architected tradeoffs."
        ),
        version="0.1.0",
    )
    app.add_exception_handler(AdvisorError, advisor_problem_handler)
    app.include_router(advisory.router)

    @app.get("/healthz", tags=["ops"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()

from fastapi import FastAPI

from app.errors import AdvisorError, advisor_problem_handler
from app.logging_config import setup_logging
from app.middleware import RequestContextMiddleware
from app.routers import advisory, metrics


def create_app() -> FastAPI:
    setup_logging()
    app = FastAPI(
        title="Bedrock Architect Advisor",
        description=(
            "Turns a plain-language workload description into a proposed AWS reference "
            "architecture with cost estimates and Well-Architected tradeoffs."
        ),
        version="0.1.0",
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_exception_handler(AdvisorError, advisor_problem_handler)
    app.include_router(advisory.router)
    app.include_router(metrics.router)

    @app.get("/healthz", tags=["ops"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()

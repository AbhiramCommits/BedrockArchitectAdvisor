# Bedrock Architect Advisor

## What this is

A FastAPI service that takes a plain-language description of a customer workload and returns a proposed AWS reference architecture. Each proposal includes AWS Pricing-based cost estimates and Well-Architected tradeoffs. The pipeline extracts structured requirements and generates the architecture via Amazon Bedrock Converse tool-forced structured output (with a deterministic fake client for local development). One run produces two writeups: a technical Markdown writeup and a plain-English executive summary. Runs and proposals are persisted in PostgreSQL 16 and exposed over a REST API at `/api/v1`.

## Local run

```sh
cp .env.example .env           # optional: defaults work without it
make up                        # builds the api image and starts db + api
make migrate                   # applies Alembic migrations to the db
curl localhost:8001/healthz    # -> {"status":"ok"}
```

Example call (compose runs with `USE_FAKE_BEDROCK=true`, so no AWS credentials are needed):

```sh
curl -X POST localhost:8001/api/v1/advisory \
  -H 'Content-Type: application/json' \
  -d '{"description": "A customer portal doing 250 requests per second with user accounts.", "budget_usd": 10}'
```

Other targets: `make test`, `make lint`, `make eval`, `make down`.

`make eval` runs the offline evaluation harness (`evals/run_eval.py`) over the 10 reference
cases in `evals/reference_cases/`, writing per-case JSON and a `report.md` into
`evals/results/`. The CI regression gate (`tests/test_eval_regression.py`) fails if the
aggregate score drops below `evals/baseline.json`.

Note: the `db` service is published on host port 5434 (5432 is a common conflict). The API listens on host port 8001.

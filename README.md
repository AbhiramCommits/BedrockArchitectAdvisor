# Bedrock Architect Advisor

## What this is

A FastAPI service that takes a plain-language description of a customer workload and returns a proposed AWS reference architecture. Each proposal includes cost estimates and Well-Architected tradeoffs. Proposals are generated via Amazon Bedrock (with a fake client for local development) and AWS pricing data. Runs and proposals are persisted in PostgreSQL 16. This is the skeleton only; the LLM generation logic lands next.

## Local run

```sh
cp .env.example .env           # optional: defaults work without it
make up                        # builds the api image and starts db + api
make migrate                   # applies Alembic migrations to the db
curl localhost:8001/healthz    # -> {"status":"ok"}
```

Other targets: `make test`, `make lint`, `make down`.

Note: the `db` service is published on host port 5434 (5432 is a common conflict). The API listens on host port 8001.

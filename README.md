# Bedrock Architect Advisor

A FastAPI service that turns a plain-language workload description into an AWS reference
architecture with cost estimates and Well-Architected tradeoffs — including both a
technical writeup and a plain-English executive summary.

## The problem, in the customer's words

> "We run a customer self-service portal where users log in to view their order history,
> update account details, and download invoices. Traffic peaks at about 250 requests per
> second during business hours, mostly reads with occasional writes. We store roughly
> 1.2 TB of new data per month in a relational database, and the data includes names,
> addresses, and order history, which we treat as internal data subject to SOC 2. We need
> the site to survive an availability-zone failure, and page loads should stay under 200
> milliseconds. State must survive restarts."

They did not say what services to use, how to size them, what it will cost, or what they
are trading away. This service does that: it extracts structured requirements, proposes a
reference architecture with an explicit tradeoff for every Well-Architected pillar,
estimates the monthly cost from the AWS Price List API, and writes up the result for two
audiences. Each run is persisted and replayable.

## Architecture

```mermaid
graph LR
    Client[Client] -->|POST /api/v1/advisory| API[FastAPI service]
    API --> Bedrock[Amazon Bedrock Converse<br/>extract -> propose -> summarize]
    API --> Pricing[AWS Price List API<br/>pricing:GetProducts]
    API --> PG[(PostgreSQL 16<br/>advisory_runs<br/>architecture_proposals<br/>price_cache)]
    Pricing -.->|TTL cache| PG
```

The first two Bedrock calls answer through a tool with a Pydantic schema, so their
outputs are validated, not regex-parsed. Throttling retries with exponential backoff,
latency and token usage are metered per run, and all pricing lookups are cached in
Postgres with a TTL. With `USE_FAKE_BEDROCK=true` the whole pipeline runs offline with a
deterministic fake client — no AWS account needed.

## End-to-end example

Input (the paragraph above, `POST /api/v1/advisory`):

```json
{"description": "We run a customer self-service portal where users log in to view their order history, update account details, and download invoices. Traffic peaks at about 250 requests per second during business hours, mostly reads with occasional writes. We store roughly 1.2 TB of new data per month in a relational database, and the data includes names, addresses, and order history, which we treat as internal data subject to SOC 2. We need the site to survive an availability-zone failure, and page loads should stay under 200 milliseconds. State must survive restarts."}
```

**Stage 1 — structured requirements** (tool-forced extraction, validated against the schema):

```json
{
  "workload_name": "fake-customer-portal",
  "workload_type": "web_app",
  "peak_requests_per_second": 250.0,
  "monthly_data_volume_gb": 1200.0,
  "data_sensitivity": "internal",
  "compliance_frameworks": ["SOC 2"],
  "availability_target": "multi_az",
  "monthly_budget_usd": 5000.0,
  "stateful": true,
  "latency_sensitivity_ms": 200,
  "assumptions_made": [
    "assumed read-heavy traffic with a 10:1 read/write ratio",
    "assumed the budget excludes data transfer costs"
  ]
}
```

**Stage 2 — proposed architecture:**

| AWS Service | Role | Justification | Pricing dimensions | Est. monthly cost |
| --- | --- | --- | --- | --- |
| Amazon ECS Fargate | Runs the containerized application tier across two AZs | Serverless compute removes node management while keeping container portability | `vcpu_hours=720`, `gb_hours=1440` | $87.44 |
| Amazon Aurora PostgreSQL | Durable stateful storage for customer data | Managed PostgreSQL with multi-AZ replication and point-in-time recovery | `instance_hours=720`, `storage_gb_months=200` | $292.56 |

One pillar assessment (reliability), with the explicit tradeoff:

> **How addressed**: Multi-AZ deployment with health checks and automated failover.
> **Tradeoff accepted**: Paying for redundant capacity in a second AZ.
> **Risk if ignored**: Single-AZ outage takes the whole workload down.

**Stage 3 — cost estimate:** total $380.00/month, currency USD, confidence `high`, no
unpriced components.

**Stage 4 — one run, two writeups:**

<table>
<tr><th>Executive summary (≤200 words, no service names up front)</th><th>Technical writeup (deterministic Markdown)</th></tr>
<tr>
<td width="45%">
<pre>
This engagement delivers a resilient customer portal that stays available during traffic spikes while keeping internal data protected. The design removes most infrastructure chores from your team, so engineers can focus on product features instead of servers. The estimated monthly cost is $380.00, covering compute, storage, and network capacity. The biggest risk is that costs could grow with traffic if scaling policies are not reviewed regularly, so we recommend a monthly cost review to keep spending predictable.
</pre>
</td>
<td width="55%">
<pre>
# Technical Writeup: fake-customer-portal

## Workload Requirements
- **Type**: web_app
- **Peak load**: 250 requests/second
- **Monthly data volume**: 1200 GB
- **Data sensitivity**: internal
- **Compliance frameworks**: SOC 2
- **Availability target**: multi_az
- **Monthly budget**: $5,000.00
- **Stateful**: yes
- **Latency sensitivity**: 200 ms

## Assumptions Made
- assumed read-heavy traffic with a 10:1 read/write ratio
- assumed the budget excludes data transfer costs

## Architecture Overview
A multi-AZ web application served by Amazon ECS Fargate behind an Application Load Balancer, with Amazon Aurora PostgreSQL for state and CloudFront for static assets.

## Components
| AWS Service | Role | Justification | Pricing dimensions | Est. cost |
| --- | --- | --- | --- | --- |
| Amazon ECS Fargate | Runs the containerized application tier across two AZs | Serverless compute removes node management | vcpu_hours=720, gb_hours=1440 | $87.44 |
| Amazon Aurora PostgreSQL | Durable stateful storage for customer data | Managed PostgreSQL with multi-AZ replication | instance_hours=720, storage_gb_months=200 | $292.56 |

## Well-Architected Tradeoffs
### Operational Excellence
- How addressed: Infrastructure-as-code deployments with CloudWatch alarms and runbooks
- Tradeoff accepted: Ops overhead of custom dashboards instead of a managed APM product
- Risk if ignored: Manual changes and unmonitored failures erode availability

### Security
- How addressed: VPC isolation, least-privilege IAM, encryption at rest and in transit
- Tradeoff accepted: Latency cost of TLS termination at the load balancer
- Risk if ignored: Data exposure and compliance violations for SOC 2

### Reliability
- How addressed: Multi-AZ deployment with health checks and automated failover
- Tradeoff accepted: Paying for redundant capacity in a second AZ
- Risk if ignored: Single-AZ outage takes the whole workload down

### Performance Efficiency
- How addressed: Right-sized Fargate tasks with autoscaling on request rate
- Tradeoff accepted: Larger tasks to absorb bursts instead of aggressive scale-in
- Risk if ignored: Latency spikes during traffic bursts

### Cost Optimization
- How addressed: Serverless scaling plus Aurora storage autoscaling
- Tradeoff accepted: Higher unit cost per vCPU-hour vs reserved EC2
- Risk if ignored: Unbounded spend during traffic spikes

### Sustainability
- How addressed: Fargate bin-packing and scale-to-zero off-peak policies
- Tradeoff accepted: Slightly slower cold starts when scaling from zero
- Risk if ignored: Idle compute wastes energy and budget

## Cost Breakdown
| Component | Monthly Cost (USD) |
| --- | --- |
| Amazon ECS Fargate | 87.44 |
| Amazon Aurora PostgreSQL | 292.56 |
- **Total**: $380.00  **Currency**: USD  **Confidence**: high
</pre>
</td>
</tr>
</table>

## Evaluation

Ten hand-written reference cases in `evals/reference_cases/` (web app, batch ETL,
streaming, ML inference, static site, internal API, HIPAA/PHI, PCI, multi-region,
hard-budget) are scored on four dimensions: extraction accuracy, service coverage
(recall minus a penalty per forbidden service), pillar completeness, and cost sanity.
Current offline results (`make eval`):

| Case | extraction | coverage | pillars | cost | overall |
| --- | --- | --- | --- | --- | --- |
| batch_etl_nightly_analytics | 0.727 | 1.000 | 1.000 | 1.000 | 0.918 |
| budget_constrained_dev_tools | 0.909 | 1.000 | 1.000 | 1.000 | 0.973 |
| internal_api_billing | 0.818 | 1.000 | 1.000 | 1.000 | 0.946 |
| ml_inference_product_recommendations | 0.818 | 1.000 | 1.000 | 1.000 | 0.946 |
| multi_region_trading_dashboard | 0.909 | 1.000 | 1.000 | 1.000 | 0.973 |
| pci_payments_gateway | 0.909 | 1.000 | 1.000 | 1.000 | 0.973 |
| phi_hipaa_patient_portal | 0.727 | 1.000 | 1.000 | 1.000 | 0.918 |
| static_site_marketing | 0.818 | 1.000 | 1.000 | 1.000 | 0.946 |
| streaming_clickstream | 0.727 | 1.000 | 1.000 | 1.000 | 0.918 |
| web_app_customer_portal | 0.727 | 1.000 | 1.000 | 1.000 | 0.918 |

Aggregate mean overall score: **0.9427**.

Methodology, stated plainly: the offline backend is a deterministic fake that echoes each
case's ground truth with a small, seeded perturbation, so these numbers measure the
pipeline and scorer plumbing — schema validation, pricing math, and score computation —
not model quality. Scoring a real model against these cases is the intended use; the
regression gate in CI (`tests/test_eval_regression.py`, threshold in `evals/baseline.json`)
fails the build if the offline aggregate regresses. The four dimensions are weighted
0.30 / 0.30 / 0.25 / 0.15 in one editable constant (`evals/scorer.py`).

## How costs are estimated

Be precise about what these numbers are:

- Unit prices come from the AWS Price List API (`pricing:GetProducts`), **on-demand list
  prices only** — no Savings Plans, reserved capacity, spot, or negotiated pricing.
- Each service maps to one representative SKU per costing dimension via a module-level
  table in `app/services/pricing.py` (e.g. Fargate vCPU-hour + GB-hour). Real deployments
  must swap in their actual SKUs and regions.
- **Inter-AZ and inter-region data transfer are excluded** unless a component explicitly
  models them; free-tier discounts are not applied.
- Lookups are cached in the `price_cache` table with a TTL (`PRICING_CACHE_TTL_SECONDS`).
- Every estimate carries a `confidence` (high/medium/low) based on how many components
  were actually priced, plus a list of unpriced components.
- These figures are a planning aid, **not a quote**.

## Setup

### Local quickstart — fake mode, zero AWS required

```sh
cp .env.example .env            # optional; defaults work without it
make up                         # postgres:16 + api (USE_FAKE_BEDROCK=true in compose)
make migrate
curl localhost:8001/healthz     # -> {"status":"ok"}

curl -X POST localhost:8001/api/v1/advisory \
  -H 'Content-Type: application/json' \
  -d '{"description": "A customer portal doing 250 requests per second with user accounts.", "budget_usd": 10}'
```

The API listens on host port 8001 and Postgres on 5434 (both ports avoid conflicts with
other local services).

### Real mode — Amazon Bedrock + Price List API

Set `USE_FAKE_BEDROCK=false` and `AWS_REGION`/`BEDROCK_MODEL_ID` in `.env`, and give your
AWS credentials this minimum policy:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": [
        "arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.anthropic.claude-sonnet-5-5",
        "arn:aws:bedrock:*::foundation-model/anthropic.claude-sonnet-5-5"
      ]
    },
    {
      "Effect": "Allow",
      "Action": "pricing:GetProducts",
      "Resource": "*"
    }
  ]
}
```

`pricing:GetProducts` can only be called in `us-east-1`, which the service already pins.

## Development

```sh
make test     # pytest with --cov=app/services --cov-fail-under=80 (includes PG integration)
make lint     # ruff check + ruff format --check
make eval     # offline evaluation harness -> evals/results/report.md
cdk synth     # offline CDK synthesis (infra/); no AWS account needed
```

CI (`.github/workflows/ci.yml`) runs lint, migrations, the full test suite against a
Postgres 16 service container, the eval harness in fake mode, an offline `cdk synth`, and
a Docker build — with no AWS credentials anywhere.

See `docs/DEPLOY.md` for the production deployment sequence, `docs/SAMPLE_ENGAGEMENT.md`
for a worked customer engagement, and `docs/LIMITATIONS.md` for an honest account of what
this does not do.

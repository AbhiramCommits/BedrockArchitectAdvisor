# Sample engagement: Northwind Portal modernization

This is how a full advisory engagement reads, from the customer's first message to the
summary their CFO hears. Every artifact below is the actual output of the system running
offline (deterministic fake Bedrock client, fixture-based pricing).

## The ask, verbatim

> We run a customer self-service portal where users log in to view their order history,
> update account details, and download invoices. Traffic peaks at about 250 requests per
> second during business hours, mostly reads with occasional writes. We store roughly
> 1.2 TB of new data per month in a relational database, and the data includes names,
> addresses, and order history, which we treat as internal data subject to SOC 2. We need
> the site to survive an availability-zone failure, and page loads should stay under 200
> milliseconds. State must survive restarts.

## What the tool heard — and what it had to assume

The extraction stage produces structured requirements and, crucially, a list of
`assumptions_made`. Those assumptions are the clarifying questions, surfaced
automatically:

| Field | Extracted value | Source of truth |
| --- | --- | --- |
| workload_type | `web_app` | "users log in... view... download" |
| peak_requests_per_second | 250 | stated |
| monthly_data_volume_gb | 1200 | "1.2 TB per month" |
| data_sensitivity | `internal` | "internal data" |
| compliance | `["SOC 2"]` | stated |
| availability | `multi_az` | "survive an AZ failure" |
| latency | 200 ms | stated |
| stateful | `true` | "state must survive restarts" |

**Assumptions made (the questions I would send back):**
1. *"Mostly reads"* — assumed a 10:1 read/write ratio. If writes are bursty (month-end
   invoice generation), the cache and connection-pool sizing change.
2. *"1.2 TB per month"* — assumed this is stored volume, not transfer. If 1.2 TB/month is
   actually egress (invoice downloads), data-transfer cost dominates and the architecture
   discussion changes completely.

## The proposed architecture

Amazon ECS Fargate (containers, two AZs) behind an Application Load Balancer, with
Amazon Aurora PostgreSQL as the system of record and CloudFront in front for static
assets and invoice PDFs.

Why this shape: the workload is a stateful CRUD application with a fixed relational
model and modest, predictable peak load. Fargate removes node patching from the
operations story while keeping container portability if the team outgrows it; Aurora
gives managed multi-AZ replication with point-in-time recovery for the SOC 2 audit
story; CloudFront absorbs the invoice-download bandwidth away from the origin.

## The tradeoff discussion (per Well-Architected pillar)

| Pillar | How addressed | Tradeoff accepted |
| --- | --- | --- |
| Operational Excellence | IaC deployments, CloudWatch alarms, runbooks | Ops overhead of hand-rolled dashboards instead of a managed APM product |
| Security | VPC isolation, least-privilege IAM, encryption at rest/in transit | TLS termination latency at the load balancer, not the backend |
| Reliability | Multi-AZ with health checks and automated failover | Paying for redundant capacity in a second AZ |
| Performance Efficiency | Right-sized Fargate tasks, autoscaling on request rate | Larger tasks to absorb bursts instead of aggressive scale-in |
| Cost Optimization | Serverless scaling + Aurora storage autoscaling | Higher per-vCPU-hour price vs. reserved EC2, in exchange for elasticity |
| Sustainability | Bin-packing and scale-to-zero off-peak policies | Slightly slower cold starts when scaling from zero |

The recurring pattern worth telling the customer explicitly: almost every "better" here
costs money or ops time. Multi-AZ costs a second copy of the fleet; autoscaling headroom
costs idle capacity; encryption costs milliseconds. The design pays for those where the
customer's own words demanded them (AZ survival, 200 ms) and refuses to pay where they
did not (no reserved capacity, no APM contract).

## Cost

- Amazon ECS Fargate — $87.44/month
- Amazon Aurora PostgreSQL — $292.56/month
- **Total: $380.00/month** (USD, on-demand list prices, confidence `high`)

## The executive summary, as read to a non-technical stakeholder

> This engagement delivers a resilient customer portal that stays available during
> traffic spikes while keeping internal data protected. The design removes most
> infrastructure chores from your team, so engineers can focus on product features
> instead of servers. The estimated monthly cost is $380.00, covering compute, storage,
> and network capacity. The biggest risk is that costs could grow with traffic if
> scaling policies are not reviewed regularly, so we recommend a monthly cost review to
> keep spending predictable.

## What I would say next, out loud

Two assumptions drove real decisions here, and both deserve a five-minute conversation:
the read/write ratio and whether 1.2 TB/month is storage or transfer. If either answer
surprises us, the cost line moves before the architecture does — which is exactly the
order you want that to happen in.

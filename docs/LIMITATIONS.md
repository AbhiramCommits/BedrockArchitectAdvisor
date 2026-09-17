# Limitations

An honest accounting of what this system does not do well, what the evaluation harness
cannot tell you, and what comes next.

## Where the LLM is unreliable

- **Numbers.** Peak RPS, data volume, and budget are plausibility guesses unless the
  customer states them. The tool forces them into a schema, which makes them *look*
  precise. They are not.
- **Service selection drift.** Model knowledge of AWS services lags the catalog, and
  selection can vary between runs. The `forbidden_services` checks catch only the
  mistakes we anticipated.
- **Compliance claims.** Saying "this satisfies HIPAA" is not evidence. Everything the
  model asserts about compliance frameworks must be reviewed by a human before it
  reaches a customer.
- **Justifications.** Explanations read well but can be post-hoc rationalizations. The
  pipeline validates *shape* (types, six pillars, non-empty text), never *truth*.
- **Nondeterminism and cost.** Real Bedrock runs vary, and each run costs tokens. The
  tool meters and reports that spend, but cannot reduce it below the current
  three-call design.

## What the eval harness does not measure

- Whether a justification is factually correct (only that it is long and non-boilerplate).
- Whether the architecture actually survives an AZ failure, meets the latency target, or
  stays under budget in production.
- Cost accuracy against a real AWS bill — the fixture prices are representative SKUs.
- Real-model behavior: the CI baseline runs on a deterministic fake that echoes each
  case's ground truth with a seeded perturbation, so the gate measures pipeline and
  scorer plumbing, not model quality.
- The executive summary's quality as prose — it is only checked for length and prompt
  constraints, not judged.

## What I would build next

1. **Multi-architecture comparison.** Generate N candidate designs per workload, price
   all of them, and present a tradeoff matrix (cost vs. availability vs. complexity)
   instead of a single answer.
2. **Trusted Advisor + Well-Architected Tool API integration.** Replace self-assessed
   pillar text with findings from the real AWS Well-Architected Tool, and cross-check
   flagged service selections against Trusted Advisor checks.
3. **Human feedback loop.** Persist accept/reject decisions per run and fine-tune or
   prompt-engineer against them; the `advisory_runs` table already gives us the corpus.
4. **RAG over AWS documentation.** Ground service claims and justifications in current
   AWS docs to fight staleness and hallucination.
5. **Golden-run regression on real Bedrock.** Run the reference cases against the real
   model on a schedule (small, budgeted token spend) to track live-model score drift
   against the offline baseline.

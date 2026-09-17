# Deploying to AWS

The `infra/` directory contains an AWS CDK (v2, Python) stack that provisions the full
production topology. `cdk synth` works with **no AWS account and no credentials** — the
stack performs no environment lookups when synthesized with the placeholder account.

## What the stack creates

| Resource | Details |
| --- | --- |
| VPC | 2 AZs, public + private subnets, 1 NAT gateway |
| ECS Fargate service | 0.5 vCPU / 1 GB, in private subnets, behind a public ALB (health check `/healthz`) |
| ECR repository | `bedrock-architect-advisor` — you push the image |
| RDS PostgreSQL 16 | `db.t4g.micro`, storage encrypted, private subnets, no public access |
| Secrets Manager | RDS master secret (generated) + `bedrock-advisor/database-url` with the composed `DATABASE_URL`, built by a small Lambda-backed custom resource |
| Task role | **only** `bedrock:InvokeModel` + `bedrock:Converse` (scoped to the model), `pricing:GetProducts`, and `secretsmanager:GetSecretValue` on the `DATABASE_URL` secret |
| CloudWatch Logs | `/ecs/bedrock-advisor`, 30-day retention |

## Prerequisites

- AWS CLI configured with credentials that can create IAM resources (admin for bootstrap).
- Node.js + the CDK CLI: `npm install -g aws-cdk`
- uv, docker, and a venv with `aws-cdk-lib`: `uv sync`

## Deploy sequence

```sh
export AWS_ACCOUNT=<your account id>
export AWS_REGION=us-east-1          # pricing:GetProducts only exists here
export CDK_DEFAULT_ACCOUNT=$AWS_ACCOUNT
export CDK_DEFAULT_REGION=$AWS_REGION

# 1. One-time bootstrap of the CDK toolkit in the account
cdk bootstrap aws://$AWS_ACCOUNT/$AWS_REGION

# 2. Sanity-check the template offline
PATH="$PWD/.venv/bin:$PATH" cdk synth

# 3. Create the infrastructure (VPC, RDS, ECR, ALB, Fargate, secrets)
cdk deploy

# 4. Build and push the container image
docker build -t bedrock-architect-advisor .
aws ecr get-login-password --region $AWS_REGION | \
  docker login --username AWS --password-stdin $AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com
docker tag bedrock-architect-advisor:latest \
  $AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/bedrock-architect-advisor:latest
docker push $AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/bedrock-architect-advisor:latest

# 5. Force a new deployment so the task picks up the image
aws ecs update-service --cluster bedrock-advisor \
  --service bedrock-advisor --force-new-deployment
```

Note: `cdk synth` runs the app with `python3` from your `PATH`; prefixing the venv as
shown ensures `aws-cdk-lib` is importable.

## Running migrations (one-off task)

The database lives in private subnets, so apply migrations from inside the VPC using a
one-off task that reuses the service's task definition:

```sh
SUBNET1=$(aws cloudformation describe-stacks --stack-name BedrockAdvisorStack \
  --query 'Stacks[0].Outputs[?OutputKey==`PrivateSubnetIds`].OutputValue' \
  --output text | cut -d, -f1)
SUBNET2=$(aws cloudformation describe-stacks --stack-name BedrockAdvisorStack \
  --query 'Stacks[0].Outputs[?OutputKey==`PrivateSubnetIds`].OutputValue' \
  --output text | cut -d, -f2)
SG=$(aws cloudformation describe-stacks --stack-name BedrockAdvisorStack \
  --query 'Stacks[0].Outputs[?OutputKey==`ServiceSecurityGroupId`].OutputValue' \
  --output text)
TASK_DEF=$(aws cloudformation describe-stacks --stack-name BedrockAdvisorStack \
  --query 'Stacks[0].Outputs[?OutputKey==`TaskDefinitionArn`].OutputValue' \
  --output text)

aws ecs run-task \
  --cluster bedrock-advisor \
  --task-definition "$TASK_DEF" \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNET1,$SUBNET2],securityGroups=[$SG],assignPublicIp=DISABLED}" \
  --overrides '{"containerOverrides":[{"name":"bedrock-advisor","command":["alembic","upgrade","head"]}]}'
```

## Approximate monthly cost

| Component | Est. USD/month |
| --- | --- |
| Application Load Balancer | ~17 |
| NAT gateway (data) | ~35 |
| RDS `db.t4g.micro` + 20 GB gp3 | ~14 |
| Fargate 0.5 vCPU / 1 GB (1 task) | ~33 |
| Secrets Manager (2 secrets) | ~1 |
| CloudWatch Logs | ~2 |
| ECR storage | <1 |
| **Total** | **~$100–110** |

Bedrock usage is on top and workload-dependent (roughly $3/$15 per million input/output
tokens for the default model). The NAT gateway is the largest fixed cost; it exists so
private-subnet tasks can reach Bedrock and the Pricing API.

## Teardown

```sh
cdk destroy
```

This deletes the stack including the RDS instance and its data
(`removal_policy=DESTROY`, `deletion_protection=false`), the ECR repository, and the
log group. There is no retained snapshot — export anything you need first.

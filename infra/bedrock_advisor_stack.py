"""Bedrock Architect Advisor deployment stack.

Synthesizes fully offline: `python infra/app.py` or `cdk synth` (no AWS account needed).
"""

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_ecs_patterns as ecs_patterns
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_rds as rds
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

MODEL_ID = "us.anthropic.claude-sonnet-5-5"
CONTAINER_NAME = "bedrock-advisor"

_DB_URL_BUILDER_CODE = """
import cfnresponse
import json
import boto3


def handler(event, context):
    try:
        client = boto3.client("secretsmanager")
        source = json.loads(
            client.get_secret_value(
                SecretId=event["ResourceProperties"]["SourceSecretArn"]
            )["SecretString"]
        )
        url = "postgresql+psycopg://{user}:{password}@{host}:{port}/{db}".format(
            user=source["username"],
            password=source["password"],
            host=source["host"],
            port=source["port"],
            db=source["dbname"],
        )
        client.put_secret_value(
            SecretId=event["ResourceProperties"]["TargetSecretArn"],
            SecretString=json.dumps({"DATABASE_URL": url}),
        )
        cfnresponse.send(event, context, cfnresponse.SUCCESS, {"Url": url})
    except Exception as exc:
        cfnresponse.send(event, context, cfnresponse.FAILED, {"Error": str(exc)})
"""


class BedrockAdvisorStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        vpc = ec2.Vpc(
            self,
            "Vpc",
            max_azs=2,
            nat_gateways=1,
        )

        repository = ecr.Repository(
            self,
            "Repository",
            repository_name="bedrock-architect-advisor",
            removal_policy=cdk.RemovalPolicy.DESTROY,
            empty_on_delete=True,
        )

        log_group = logs.LogGroup(
            self,
            "LogGroup",
            log_group_name="/ecs/bedrock-advisor",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )

        cluster = ecs.Cluster(self, "Cluster", vpc=vpc, cluster_name="bedrock-advisor")

        database = rds.DatabaseInstance(
            self,
            "Database",
            engine=rds.DatabaseInstanceEngine.postgres(version=rds.PostgresEngineVersion.VER_16_4),
            instance_type=ec2.InstanceType.of(
                ec2.InstanceClass.BURSTABLE4_GRAVITON, ec2.InstanceSize.MICRO
            ),
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS),
            database_name="advisor",
            credentials=rds.Credentials.from_generated_secret("advisor"),
            storage_encrypted=True,
            multi_az=False,
            publicly_accessible=False,
            deletion_protection=False,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )

        database_url_secret = secretsmanager.Secret(
            self,
            "DatabaseUrlSecret",
            secret_name="bedrock-advisor/database-url",
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )

        builder = lambda_.Function(
            self,
            "DatabaseUrlBuilder",
            runtime=lambda_.Runtime.PYTHON_3_11,
            handler="index.handler",
            code=lambda_.InlineCode(_DB_URL_BUILDER_CODE),
            timeout=cdk.Duration.seconds(60),
        )
        builder.add_permission(
            "CloudFormationInvoke",
            principal=iam.ServicePrincipal("cloudformation.amazonaws.com"),
        )
        builder.add_to_role_policy(
            iam.PolicyStatement(
                actions=["secretsmanager:GetSecretValue"],
                resources=[database.secret.secret_arn],
            )
        )
        builder.add_to_role_policy(
            iam.PolicyStatement(
                actions=["secretsmanager:PutSecretValue"],
                resources=[database_url_secret.secret_arn],
            )
        )
        cdk.CustomResource(
            self,
            "DatabaseUrlResource",
            service_token=builder.function_arn,
            properties={
                "SourceSecretArn": database.secret.secret_arn,
                "TargetSecretArn": database_url_secret.secret_arn,
            },
        )

        task_role = iam.Role(
            self,
            "TaskRole",
            assumed_by=iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
        )
        task_role.add_to_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel"],
                resources=[
                    f"arn:aws:bedrock:{self.region}:{self.account}:inference-profile/{MODEL_ID}",
                    # The profile can send a request to several US regions.
                    f"arn:aws:bedrock:*::foundation-model/{MODEL_ID.removeprefix('us.')}",
                ],
            )
        )
        task_role.add_to_policy(
            iam.PolicyStatement(actions=["pricing:GetProducts"], resources=["*"])
        )
        task_role.add_to_policy(
            iam.PolicyStatement(
                actions=["secretsmanager:GetSecretValue"],
                resources=[database_url_secret.secret_arn],
            )
        )

        service = ecs_patterns.ApplicationLoadBalancedFargateService(
            self,
            "Service",
            cluster=cluster,
            cpu=512,
            memory_limit_mib=1024,
            desired_count=1,
            task_image_options=ecs_patterns.ApplicationLoadBalancedTaskImageOptions(
                image=ecs.ContainerImage.from_ecr_repository(repository, "latest"),
                container_name=CONTAINER_NAME,
                container_port=8000,
                task_role=task_role,
                environment={
                    "AWS_REGION": self.region,
                    "BEDROCK_MODEL_ID": MODEL_ID,
                    "USE_FAKE_BEDROCK": "false",
                    "PRICING_CACHE_TTL_SECONDS": "3600",
                },
                secrets={
                    "DATABASE_URL": ecs.Secret.from_secrets_manager(
                        database_url_secret, "DATABASE_URL"
                    ),
                },
                log_driver=ecs.LogDrivers.aws_logs(
                    stream_prefix="bedrock-advisor", log_group=log_group
                ),
            ),
            public_load_balancer=True,
            task_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS),
            circuit_breaker=ecs.DeploymentCircuitBreaker(rollback=True),
            min_healthy_percent=100,
        )
        database_url_secret.grant_read(service.task_definition.execution_role)
        service.target_group.configure_health_check(
            path="/healthz", interval=cdk.Duration.seconds(30)
        )
        database.connections.allow_default_port_from(service.service)

        cdk.CfnOutput(
            self, "LoadBalancerDnsName", value=service.load_balancer.load_balancer_dns_name
        )
        cdk.CfnOutput(self, "RepositoryUri", value=repository.repository_uri)
        cdk.CfnOutput(self, "DatabaseUrlSecretArn", value=database_url_secret.secret_arn)
        cdk.CfnOutput(self, "ClusterName", value=cluster.cluster_name)
        cdk.CfnOutput(self, "TaskDefinitionArn", value=service.task_definition.task_definition_arn)
        cdk.CfnOutput(
            self,
            "PrivateSubnetIds",
            value=cdk.Fn.join(",", [subnet.subnet_id for subnet in vpc.private_subnets]),
        )
        cdk.CfnOutput(
            self,
            "ServiceSecurityGroupId",
            value=service.service.connections.security_groups[0].security_group_id,
        )

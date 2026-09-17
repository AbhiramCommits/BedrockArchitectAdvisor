"""Verify the CDK stack synthesizes offline (no AWS account or credentials)."""

import importlib.util
import sys
from pathlib import Path

import pytest

INFRA_DIR = Path(__file__).resolve().parents[1] / "infra"
sys.path.insert(0, str(INFRA_DIR))

spec = importlib.util.spec_from_file_location("infra_app", INFRA_DIR / "app.py")
assert spec is not None and spec.loader is not None
infra_app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(infra_app)


@pytest.fixture(scope="module")
def assembly():
    app = infra_app.build_app()
    az_key = "availability-zones:account=111111111111:region=us-east-1"
    assert app.node.try_get_context(az_key) is not None
    return app.synth()


@pytest.fixture(scope="module")
def template(assembly):
    return assembly.get_stack_by_name("BedrockAdvisorStack").template


def test_stack_synthesizes_required_resources(template) -> None:
    resources = template["Resources"]
    assert "AWS::RDS::DBInstance" in [r["Type"] for r in resources.values()]
    assert "AWS::ElasticLoadBalancingV2::LoadBalancer" in [r["Type"] for r in resources.values()]
    assert "AWS::ECS::Service" in [r["Type"] for r in resources.values()]
    assert "AWS::SecretsManager::Secret" in [r["Type"] for r in resources.values()]
    assert "AWS::Logs::LogGroup" in [r["Type"] for r in resources.values()]


def test_task_role_only_has_minimum_permissions(template) -> None:
    policy_docs = [
        resource["Properties"]["PolicyDocument"]
        for resource in template["Resources"].values()
        if resource["Type"] == "AWS::IAM::Policy"
    ]
    allowed_actions: set[str] = set()
    for doc in policy_docs:
        for statement in doc["Statement"]:
            actions = statement["Action"]
            if isinstance(actions, str):
                allowed_actions.add(actions)
            else:
                allowed_actions.update(actions)
    assert {"bedrock:InvokeModel", "bedrock:Converse", "pricing:GetProducts"} <= allowed_actions
    assert "secretsmanager:GetSecretValue" in allowed_actions
    assert not any(action.startswith("s3:") for action in allowed_actions)
    assert not any(action.startswith("dynamodb:") for action in allowed_actions)


def test_database_is_encrypted(template) -> None:
    databases = [
        resource["Properties"]
        for resource in template["Resources"].values()
        if resource["Type"] == "AWS::RDS::DBInstance"
    ]
    assert databases
    assert all(db.get("StorageEncrypted", False) for db in databases)
    assert all(db["DBInstanceClass"].startswith("db.t4g") for db in databases)


def test_outputs_expose_dns_and_secret(template) -> None:
    outputs = template["Outputs"]
    assert "LoadBalancerDnsName" in outputs
    assert "RepositoryUri" in outputs
    assert "DatabaseUrlSecretArn" in outputs

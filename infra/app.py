"""CDK app entrypoint.

Run `python infra/app.py` (or `cdk synth`) from the repository root to synthesize
the CloudFormation template. Synthesis is fully offline.
"""

import os

import aws_cdk as cdk
from bedrock_advisor_stack import BedrockAdvisorStack

PLACEHOLDER_ACCOUNT = "111111111111"
PLACEHOLDER_REGION = "us-east-1"

# Pinned for offline synthesis only. Real deployments (with AWS credentials) look up
# the account's actual availability zones and cache them in cdk.context.json.
OFFLINE_AZS = ["us-east-1a", "us-east-1b"]


def build_app() -> cdk.App:
    account = os.environ.get("CDK_DEFAULT_ACCOUNT", PLACEHOLDER_ACCOUNT)
    region = os.environ.get("CDK_DEFAULT_REGION", PLACEHOLDER_REGION)
    app = cdk.App()
    if account == PLACEHOLDER_ACCOUNT:
        app.node.set_context(f"availability-zones:account={account}:region={region}", OFFLINE_AZS)
    BedrockAdvisorStack(
        app,
        "BedrockAdvisorStack",
        env=cdk.Environment(account=account, region=region),
    )
    return app


if __name__ == "__main__":
    build_app().synth()

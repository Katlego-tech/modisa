"""CDK app for the scripted stand-in stack (a wiring check, not a model).

Deploy it and destroy it from the repo root, after the real stacks are deployed:

    npx -y aws-cdk@2.1149.0 deploy -a ".venv/bin/python -m infra.standin.app" \\
        -o <dir> modisa-standin

Unlike the main app, this one calls AWS at synth time (it reads the gateway ARN from the
modisa-gateway stack outputs), so it is not synthesized in CI. Pass `-c modisa:gatewayArn=...`
to skip that lookup.
"""

from __future__ import annotations

import os

import boto3
from aws_cdk import App, Environment, Tags

from infra.config import STACK_NAMES, load_context, region
from infra.standin.stack import GATEWAY_ARN_CONTEXT, StandinStack

STANDIN_STACK_NAME = "modisa-standin"


def gateway_arn_from_stack() -> str:
    cloudformation = boto3.client("cloudformation", region_name=region())
    stack = cloudformation.describe_stacks(StackName=STACK_NAMES["gateway"])["Stacks"][0]
    outputs = {o["OutputKey"]: o["OutputValue"] for o in stack.get("Outputs", [])}
    return outputs["GatewayArn"]


def build_standin_app(app: App | None = None) -> App:
    app = app or App()
    context = load_context()
    gateway_arn = app.node.try_get_context(GATEWAY_ARN_CONTEXT) or gateway_arn_from_stack()
    Tags.of(app).add("project", "modisa")
    StandinStack(
        app,
        STANDIN_STACK_NAME,
        stack_name=STANDIN_STACK_NAME,
        env=Environment(
            account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
            region=os.environ.get("MODISA_REGION") or context["modisa:region"],
        ),
        description="Modisa scripted stand-in, not a model (temporary wiring check; no data)",
        gateway_arn=gateway_arn,
    )
    return app


if __name__ == "__main__":
    build_standin_app().synth()

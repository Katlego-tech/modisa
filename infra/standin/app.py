"""CDK app for the scripted stand-in stack (a wiring check, not a model).

Deploy it and destroy it from the repo root, after the real stacks are deployed:

    npx -y aws-cdk@2.1149.0 deploy -a ".venv/bin/python -m infra.standin.app" \\
        -o <dir> modisa-standin

Unlike the main app, this one calls AWS at synth time (it reads the outputs of the deployed
stacks), so it is not synthesized in CI. Pass `-c modisa:gatewayArn=...` to skip the gateway ARN
lookup only; the other values are always read.
"""

from __future__ import annotations

import os
from typing import Any

import boto3
from aws_cdk import App, Environment, Tags

from infra.config import STACK_NAMES, function_name, load_context, region
from infra.standin.stack import GATEWAY_ARN_CONTEXT, StandinInputs, StandinStack

STANDIN_STACK_NAME = "modisa-standin"


def _outputs(cloudformation: Any, key: str) -> dict[str, str]:
    stack = cloudformation.describe_stacks(StackName=STACK_NAMES[key])["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in stack.get("Outputs", [])}


def read_inputs(gateway_arn: str | None, allowed_origins: list[str]) -> StandinInputs:
    cloudformation = boto3.client("cloudformation", region_name=region())
    gateway = _outputs(cloudformation, "gateway")
    guardrail = _outputs(cloudformation, "guardrail")
    identity = _outputs(cloudformation, "identity")
    functions = _outputs(cloudformation, "functions")
    data = _outputs(cloudformation, "data")
    keys = {
        "technicians": "TechniciansTableName",
        "machines": "MachinesTableName",
        "tickets": "TicketsTableName",
        "pending_actions": "PendingActionsTableName",
        "audit_log": "AuditLogTableName",
    }
    return StandinInputs(
        gateway_arn=gateway_arn or gateway["GatewayArn"],
        gateway_url=gateway["GatewayUrl"],
        guardrail_id=guardrail["GuardrailId"],
        guardrail_arn=guardrail["GuardrailArn"],
        guardrail_version=guardrail["GuardrailVersion"],
        user_pool_id=identity["UserPoolId"],
        client_id=identity["UserPoolClientId"],
        table_names={key: data[output] for key, output in keys.items()},
        approve_function=(function_name("approve"), functions["ApproveFunctionArn"]),
        decline_function=(function_name("decline"), functions["DeclineFunctionArn"]),
        allowed_origins=allowed_origins,
    )


def build_standin_app(app: App | None = None, inputs: StandinInputs | None = None) -> App:
    app = app or App()
    context = load_context()
    if inputs is None:
        origins = (
            app.node.try_get_context("modisa:allowedOrigins") or context["modisa:allowedOrigins"]
        )
        inputs = read_inputs(app.node.try_get_context(GATEWAY_ARN_CONTEXT), list(origins))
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
        inputs=inputs,
    )
    return app


if __name__ == "__main__":
    build_standin_app().synth()

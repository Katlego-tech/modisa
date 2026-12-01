# pyright: reportArgumentType=false, reportAssignmentType=false
"""Entry point: builds the five Modisa stacks."""

from __future__ import annotations

import os
from pathlib import Path

from aws_cdk import App, Environment, Tags
from aws_cdk.aws_lambda import IFunction

from infra.config import STACK_NAMES, TOOL_NAMES, load_context
from infra.stacks.api_stack import ApiStack
from infra.stacks.data_stack import DataStack
from infra.stacks.functions_stack import FunctionsStack
from infra.stacks.gateway_stack import GatewayStack
from infra.stacks.guardrail_stack import GuardrailStack
from infra.stacks.harness_stack import HarnessStack
from infra.stacks.identity_stack import IdentityStack


def build_app(app: App | None = None) -> App:
    app = app or App()
    for key, value in load_context().items():
        if app.node.try_get_context(key) is None:
            app.node.set_context(key, value)
    env = Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=app.node.try_get_context("modisa:region"),
    )
    Tags.of(app).add("project", "modisa")

    identity = IdentityStack(
        app,
        "Identity",
        stack_name=STACK_NAMES["identity"],
        env=env,
        description="Modisa (synthetic lab fleet): Cognito user pool for the technicians",
    )
    data = DataStack(
        app,
        "Data",
        stack_name=STACK_NAMES["data"],
        env=env,
        description="Modisa (synthetic lab fleet): five DynamoDB tables",
        prefix=app.node.try_get_context("modisa:prefix"),
    )
    functions = FunctionsStack(
        app,
        "Functions",
        stack_name=STACK_NAMES["functions"],
        env=env,
        description="Modisa (synthetic lab fleet): tool and approval Lambda functions",
        tables=data.tables,
        user_pool_id=identity.user_pool.user_pool_id,
        app_client_id=identity.client.user_pool_client_id,
    )
    guardrail = GuardrailStack(
        app,
        "Guardrail",
        stack_name=STACK_NAMES["guardrail"],
        env=env,
        description="Modisa (synthetic lab fleet): Bedrock guardrail",
    )
    tool_functions: dict[str, IFunction] = {n: functions.functions[n] for n in TOOL_NAMES}
    gateway = GatewayStack(
        app,
        "Gateway",
        stack_name=STACK_NAMES["gateway"],
        env=env,
        description="Modisa (synthetic lab fleet): AgentCore gateway with six Lambda tools",
        tool_functions=tool_functions,
    )
    harness = HarnessStack(
        app,
        "Harness",
        stack_name=STACK_NAMES["harness"],
        env=env,
        description="Modisa (synthetic lab fleet): AgentCore harness and its execution role",
        gateway=gateway.gateway,
        guardrail=guardrail.guardrail,
        guardrail_version=guardrail.version,
        model_id=app.node.try_get_context("modisa:modelId"),
        model_provider=app.node.try_get_context("modisa:modelProvider") or "bedrock",
        model_api_key_provider=app.node.try_get_context("modisa:modelApiKeyProvider"),
    )
    ApiStack(
        app,
        "Api",
        stack_name=STACK_NAMES["api"],
        env=env,
        description="Modisa (synthetic lab fleet): browser API with streaming Function URL",
        prefix=app.node.try_get_context("modisa:prefix"),
        harness_arn=harness.harness.attr_arn,
        harness_name="modisa",
        gateway_url=gateway.gateway.attr_gateway_url,
        guardrail_id=guardrail.guardrail.attr_guardrail_id,
        guardrail_arn=guardrail.guardrail.attr_guardrail_arn,
        guardrail_version=guardrail.version.attr_version,
        user_pool_id=identity.user_pool.user_pool_id,
        client_id=identity.client.user_pool_client_id,
        table_names={key: table.table_name for key, table in data.tables.items()},
        approve_function=(
            functions.functions["approve"].function_name,
            functions.functions["approve"].function_arn,
        ),
        decline_function=(
            functions.functions["decline"].function_name,
            functions.functions["decline"].function_arn,
        ),
        allowed_origins=list(app.node.try_get_context("modisa:allowedOrigins")),
        model_provider=harness.model_provider,
    )
    return app


if __name__ == "__main__":
    # The CLI runs from infra/ but the app runs from the repo root; keep the output in infra/.
    outdir = Path(__file__).parent / os.environ.get("CDK_OUTDIR", "cdk.out")
    build_app(App(outdir=str(outdir))).synth()

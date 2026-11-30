# pyright: reportArgumentType=false, reportAssignmentType=false
"""Entry point: builds the five Modisa stacks."""

from __future__ import annotations

import os
from pathlib import Path

from aws_cdk import App, Environment, Tags
from aws_cdk.aws_lambda import IFunction

from infra.config import STACK_NAMES, TOOL_NAMES, load_context
from infra.stacks.data_stack import DataStack
from infra.stacks.functions_stack import FunctionsStack
from infra.stacks.gateway_stack import GatewayStack
from infra.stacks.guardrail_stack import GuardrailStack
from infra.stacks.harness_stack import HarnessStack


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
    HarnessStack(
        app,
        "Harness",
        stack_name=STACK_NAMES["harness"],
        env=env,
        description="Modisa (synthetic lab fleet): AgentCore harness and its execution role",
        gateway=gateway.gateway,
        guardrail=guardrail.guardrail,
        guardrail_version=guardrail.version,
        model_id=app.node.try_get_context("modisa:modelId"),
    )
    return app


if __name__ == "__main__":
    # The CLI runs from infra/ but the app runs from the repo root; keep the output in infra/.
    outdir = Path(__file__).parent / os.environ.get("CDK_OUTDIR", "cdk.out")
    build_app(App(outdir=str(outdir))).synth()

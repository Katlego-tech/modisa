"""Eight Lambda functions, each with its own log group and its own least-privilege role."""

# pyright: reportArgumentType=false
# (jsii stubs differ from IPrincipal/IRole only in parameter names)
from __future__ import annotations

from typing import Any

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct

from agent.store import ENV_VARS
from infra.bundling import function_code
from infra.config import ENDPOINT_NAMES, TOOL_NAMES, function_name, role_name

HANDLERS = {
    **{name: f"functions.tools.{name}_handler" for name in TOOL_NAMES},
    "approve": "functions.approve.approve_handler",
    "decline": "functions.approve.decline_handler",
}

# (effect, actions, table keys) per function; the stack is built from this table.
Grant = tuple[str, tuple[str, ...], tuple[str, ...]]
GET, QUERY, PUT, UPDATE, DELETE = (
    "dynamodb:GetItem",
    "dynamodb:Query",
    "dynamodb:PutItem",
    "dynamodb:UpdateItem",
    "dynamodb:DeleteItem",
)
AUDIT: Grant = ("Allow", (PUT,), ("audit_log",))

GRANTS: dict[str, tuple[Grant, ...]] = {
    "list_my_tickets": (
        ("Allow", (QUERY,), ("tickets",)),
        ("Allow", (GET,), ("technicians",)),
        AUDIT,
    ),
    "get_ticket": (
        ("Allow", (GET,), ("tickets",)),
        ("Allow", (GET,), ("technicians",)),
        AUDIT,
    ),
    "list_lab_machines": (
        ("Allow", (QUERY,), ("machines",)),
        ("Allow", (GET,), ("technicians",)),
        AUDIT,
    ),
    "get_machine_status": (("Allow", (GET,), ("machines", "technicians")), AUDIT),
    "request_restart": (
        ("Allow", (GET,), ("machines", "technicians", "tickets")),
        ("Allow", (PUT,), ("pending_actions", "audit_log")),
        ("Deny", (PUT, UPDATE, DELETE), ("machines",)),
    ),
    "add_ticket_note": (
        ("Allow", (UPDATE,), ("tickets",)),
        ("Allow", (GET,), ("technicians",)),
        AUDIT,
    ),
    "approve": (
        ("Allow", (GET,), ("technicians",)),
        ("Allow", (GET, UPDATE), ("pending_actions",)),
        ("Allow", (GET, UPDATE), ("machines",)),
        AUDIT,
    ),
    "decline": (("Allow", (GET, UPDATE), ("pending_actions",)), AUDIT),
}


def pascal(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


class FunctionsStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        tables: dict[str, dynamodb.Table],
        user_pool_id: str,
        app_client_id: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        code = function_code()
        env = {ENV_VARS[key]: table.table_name for key, table in tables.items()}
        # Only the six tool functions verify a sign-in token; approve and decline do not.
        tool_env = {
            **env,
            "COGNITO_USER_POOL_ID": user_pool_id,
            "COGNITO_APP_CLIENT_ID": app_client_id,
        }
        self.functions: dict[str, lambda_.Function] = {}
        self.roles: dict[str, iam.Role] = {}
        for name in (*TOOL_NAMES, *ENDPOINT_NAMES):
            fn_name = function_name(name)
            log_group = logs.LogGroup(
                self,
                f"{pascal(name)}Logs",
                log_group_name=f"/aws/lambda/{fn_name}",
                retention=logs.RetentionDays.TWO_WEEKS,
                removal_policy=RemovalPolicy.DESTROY,
            )
            role = iam.Role(
                self,
                f"{pascal(name)}Role",
                role_name=role_name(name),
                assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
            )
            statements = [
                iam.PolicyStatement(
                    effect=iam.Effect.ALLOW,
                    actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                    resources=[log_group.log_group_arn],
                )
            ]
            for effect, actions, keys in GRANTS[name]:
                statements.append(
                    iam.PolicyStatement(
                        effect=iam.Effect.DENY if effect == "Deny" else iam.Effect.ALLOW,
                        actions=list(actions),
                        resources=[tables[key].table_arn for key in keys],
                    )
                )
            policy = iam.Policy(self, f"{pascal(name)}Policy", statements=statements)
            policy.attach_to_role(role)
            fn = lambda_.Function(
                self,
                f"{pascal(name)}Function",
                function_name=fn_name,
                runtime=lambda_.Runtime.PYTHON_3_13,
                architecture=lambda_.Architecture.ARM_64,
                handler=HANDLERS[name],
                code=code,
                timeout=Duration.seconds(10),
                memory_size=256,
                environment=tool_env if name in TOOL_NAMES else env,
                log_group=log_group,
                role=role,
            )
            fn.node.add_dependency(policy)
            self.functions[name] = fn
            self.roles[name] = role
            CfnOutput(self, f"{pascal(name)}FunctionArn", value=fn.function_arn)

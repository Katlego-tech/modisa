"""The browser-facing API: one streaming Lambda behind a Function URL that checks every caller."""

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

WRAPPER = "/var/task/functions/stream_wrapper.sh"


class InvokeApi(Construct):
    """The function, its role, its Sessions table and its Function URL.

    Table names, function ARNs and the other inputs are plain strings, so a stack in another
    app (the scripted stand-in) can reuse this construct with values read from deployed stacks.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        name_prefix: str,
        harness_arn: str,
        harness_name: str,
        gateway_url: str,
        guardrail_id: str,
        guardrail_arn: str,
        guardrail_version: str,
        user_pool_id: str,
        client_id: str,
        table_names: dict[str, str],
        approve_function: tuple[str, str],
        decline_function: tuple[str, str],
        allowed_origins: list[str],
        model_provider: str = "bedrock",
    ) -> None:
        super().__init__(scope, construct_id)
        stack = Stack.of(self)
        partition, region, account = stack.partition, stack.region, stack.account

        def table_arn(name: str) -> str:
            return f"arn:{partition}:dynamodb:{region}:{account}:table/{name}"

        self.sessions = dynamodb.Table(
            self,
            "Sessions",
            table_name=f"{name_prefix}Sessions",
            partition_key=dynamodb.Attribute(
                name="technician_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(name="session_id", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ttl",
            removal_policy=RemovalPolicy.DESTROY,
        )
        function_name = f"{name_prefix}invoke"
        log_group = logs.LogGroup(
            self,
            "Logs",
            log_group_name=f"/aws/lambda/{function_name}",
            retention=logs.RetentionDays.TWO_WEEKS,
            removal_policy=RemovalPolicy.DESTROY,
        )
        self.role = iam.Role(
            self,
            "Role",
            role_name=f"{name_prefix}fn-invoke",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
        )
        runtime = (
            f"arn:{partition}:bedrock-agentcore:{region}:{account}:runtime/harness_{harness_name}-*"
        )

        def allow(actions: list[str], resources: list[str]) -> iam.PolicyStatement:
            return iam.PolicyStatement(
                effect=iam.Effect.ALLOW, actions=actions, resources=resources
            )

        statements = [
            allow(["logs:CreateLogStream", "logs:PutLogEvents"], [log_group.log_group_arn]),
            # InvokeHarness is authorized for both actions on the harness itself, and the harness
            # runs on a Runtime of its own; both are this one harness only.
            allow(
                ["bedrock-agentcore:InvokeHarness", "bedrock-agentcore:InvokeAgentRuntime"],
                [harness_arn, harness_arn + "/*"],
            ),
            allow(["bedrock-agentcore:InvokeAgentRuntime"], [runtime, runtime + "/*"]),
            allow(["bedrock:ApplyGuardrail"], [guardrail_arn]),
            allow(["lambda:InvokeFunction"], [approve_function[1], decline_function[1]]),
            allow(["dynamodb:GetItem"], [table_arn(table_names["technicians"])]),
            allow(["dynamodb:Query", "dynamodb:GetItem"], [table_arn(table_names["tickets"])]),
            allow(["dynamodb:Query"], [table_arn(table_names["machines"])]),
            # UpdateItem: a guardrail stop cancels the turn's still-PENDING restart (and frees its
            # machine lock row, in the same table). The status condition lives in agent/approval.
            allow(
                ["dynamodb:GetItem", "dynamodb:UpdateItem"],
                [table_arn(table_names["pending_actions"])],
            ),
            allow(["dynamodb:PutItem", "dynamodb:Query"], [table_arn(table_names["audit_log"])]),
            allow(
                [
                    "dynamodb:GetItem",
                    "dynamodb:PutItem",
                    "dynamodb:UpdateItem",
                    "dynamodb:Query",
                ],
                [self.sessions.table_arn],
            ),
        ]
        policy = iam.Policy(self, "Policy", statements=statements)
        policy.attach_to_role(self.role)

        environment = {
            **{ENV_VARS[key]: name for key, name in table_names.items()},
            "SESSIONS_TABLE": self.sessions.table_name,
            "HARNESS_ARN": harness_arn,
            "GATEWAY_URL": gateway_url,
            "GUARDRAIL_ID": guardrail_id,
            "GUARDRAIL_VERSION": guardrail_version,
            "APPROVE_FUNCTION": approve_function[0],
            "DECLINE_FUNCTION": decline_function[0],
            "COGNITO_USER_POOL_ID": user_pool_id,
            "COGNITO_APP_CLIENT_ID": client_id,
            # Any value but "bedrock" makes the function check the model's text with
            # ApplyGuardrail (OUTPUT) before it streams it.
            "MODEL_PROVIDER": model_provider,
            "AWS_LAMBDA_EXEC_WRAPPER": WRAPPER,
            # The loop never exits, so block-buffered stdout would never reach the logs.
            "PYTHONUNBUFFERED": "1",
        }
        self.function = lambda_.Function(
            self,
            "Function",
            function_name=function_name,
            description="Modisa browser API: verifies the caller, streams the agent's answer",
            runtime=lambda_.Runtime.PYTHON_3_13,
            architecture=lambda_.Architecture.ARM_64,
            handler="functions.invoke.handle",
            code=function_code(),
            timeout=Duration.seconds(150),
            memory_size=512,
            environment=environment,
            log_group=log_group,
            role=self.role,
        )
        self.function.node.add_dependency(policy)
        self.url = self.function.add_function_url(
            auth_type=lambda_.FunctionUrlAuthType.NONE,
            invoke_mode=lambda_.InvokeMode.RESPONSE_STREAM,
            cors=lambda_.FunctionUrlCorsOptions(
                allowed_origins=allowed_origins,
                allowed_methods=[lambda_.HttpMethod.GET, lambda_.HttpMethod.POST],
                allowed_headers=["authorization", "content-type"],
                max_age=Duration.seconds(300),
            ),
        )


class ApiStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        prefix: str,
        harness_arn: str,
        harness_name: str,
        gateway_url: str,
        guardrail_id: str,
        guardrail_arn: str,
        guardrail_version: str,
        user_pool_id: str,
        client_id: str,
        table_names: dict[str, str],
        approve_function: tuple[str, str],
        decline_function: tuple[str, str],
        allowed_origins: list[str],
        model_provider: str = "bedrock",
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.api = InvokeApi(
            self,
            "Invoke",
            name_prefix=prefix,
            harness_arn=harness_arn,
            harness_name=harness_name,
            gateway_url=gateway_url,
            guardrail_id=guardrail_id,
            guardrail_arn=guardrail_arn,
            guardrail_version=guardrail_version,
            user_pool_id=user_pool_id,
            client_id=client_id,
            table_names=table_names,
            approve_function=approve_function,
            decline_function=decline_function,
            allowed_origins=allowed_origins,
            model_provider=model_provider,
        )
        CfnOutput(self, "InvokeFunctionUrl", value=self.api.url.url)

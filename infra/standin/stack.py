"""Scripted stand-in, not a model: the stack that lets a harness reach the real Gateway.

The account cannot invoke a Bedrock model, so the real harness cannot answer. To prove the
wiring (harness, Gateway, tool functions, tables, identity) this stack deploys a SEPARATE test
harness whose "model" is a scripted stand-in Lambda that emits the tool calls a script dictates.
It is a test configuration only, never the submitted agent's model, and it is destroyed with
its stack. The Function URL returns no data.
"""

# pyright: reportArgumentType=false
# (jsii stubs differ from IPrincipal/IRole only in parameter names)
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aws_cdk import CfnOutput, CfnTag, Duration, RemovalPolicy, Stack
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct

from infra.stacks.api_stack import InvokeApi

CODE_DIR = Path(__file__).resolve().parent
MODEL_FUNCTION_NAME = "modisa-standin-model"
HARNESS_NAME = "modisa_standin"
GATEWAY_TOOL_NAME = "modisa-gateway"
GATEWAY_ARN_CONTEXT = "modisa:gatewayArn"
SYSTEM_PROMPT = "Scripted stand-in wiring check, not a model."


API_PREFIX = "modisa-standin-"


@dataclass(frozen=True)
class StandinInputs:
    """Values read from the deployed stacks at synth time."""

    gateway_arn: str
    gateway_url: str
    guardrail_id: str
    guardrail_arn: str
    guardrail_version: str
    user_pool_id: str
    client_id: str
    table_names: dict[str, str]
    approve_function: tuple[str, str]
    decline_function: tuple[str, str]
    allowed_origins: list[str]


class StandinStack(Stack):
    def __init__(
        self, scope: Construct, construct_id: str, *, inputs: StandinInputs, **kwargs: Any
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        gateway_arn = inputs.gateway_arn
        partition, region, account = self.partition, self.region, self.account

        log_group = logs.LogGroup(
            self,
            "ModelLogs",
            log_group_name=f"/aws/lambda/{MODEL_FUNCTION_NAME}",
            retention=logs.RetentionDays.ONE_DAY,
            removal_policy=RemovalPolicy.DESTROY,
        )
        model_role = iam.Role(
            self,
            "ModelRole",
            role_name="modisa-standin-fn-model",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
        )
        model_role.attach_inline_policy(
            iam.Policy(
                self,
                "ModelLogsPolicy",
                statements=[
                    iam.PolicyStatement(
                        actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                        resources=[log_group.log_group_arn],
                    )
                ],
            )
        )
        model = lambda_.Function(
            self,
            "ModelFunction",
            function_name=MODEL_FUNCTION_NAME,
            description="Scripted stand-in, not a model (wiring check only)",
            runtime=lambda_.Runtime.PYTHON_3_13,
            architecture=lambda_.Architecture.ARM_64,
            handler="standin_model.handler",
            code=lambda_.Code.from_asset(str(CODE_DIR), exclude=["*.pyc", "__pycache__"]),
            role=model_role,
            log_group=log_group,
            timeout=Duration.seconds(10),
            memory_size=128,
        )
        model_url = model.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        agentcore_arn = f"arn:{partition}:bedrock-agentcore:{region}:{account}"
        role = iam.Role(
            self,
            "HarnessRole",
            role_name="modisa-standin-harness-exec",
            assumed_by=iam.ServicePrincipal(
                "bedrock-agentcore.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": account},
                    "ArnLike": {
                        "aws:SourceArn": [
                            f"{agentcore_arn}:harness/{HARNESS_NAME}-*",
                            f"{agentcore_arn}:runtime/harness_{HARNESS_NAME}-*",
                        ]
                    },
                },
            ),
        )
        logs_arn = f"arn:{partition}:logs:{region}:{account}:log-group"
        runtime_logs = f"{logs_arn}:/aws/bedrock-agentcore/runtimes/*"
        allow = iam.Effect.ALLOW
        policy = iam.Policy(
            self,
            "HarnessPolicy",
            statements=[
                iam.PolicyStatement(
                    sid="InvokeGateway",
                    effect=allow,
                    actions=["bedrock-agentcore:InvokeGateway"],
                    resources=[gateway_arn],
                ),
                iam.PolicyStatement(
                    sid="RuntimeLogGroups",
                    effect=allow,
                    actions=["logs:CreateLogGroup", "logs:DescribeLogStreams"],
                    resources=[runtime_logs],
                ),
                iam.PolicyStatement(
                    sid="RuntimeLogDescribe",
                    effect=allow,
                    actions=["logs:DescribeLogGroups"],
                    resources=[f"{logs_arn}:*"],
                ),
                iam.PolicyStatement(
                    sid="RuntimeLogStreams",
                    effect=allow,
                    actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                    resources=[f"{runtime_logs}:log-stream:*"],
                ),
                iam.PolicyStatement(
                    sid="WorkloadIdentity",
                    effect=allow,
                    actions=[
                        "bedrock-agentcore:GetWorkloadAccessToken",
                        "bedrock-agentcore:GetWorkloadAccessTokenForJWT",
                        "bedrock-agentcore:GetWorkloadAccessTokenForUserId",
                    ],
                    resources=[
                        f"{agentcore_arn}:workload-identity-directory/default",
                        f"{agentcore_arn}:workload-identity-directory/default/"
                        f"workload-identity/harness_{HARNESS_NAME}-*",
                    ],
                ),
                iam.PolicyStatement(
                    sid="ServiceOnlyWildcard",
                    effect=allow,
                    # These actions accept no resource ARN, so "*" is the only valid value.
                    actions=[
                        "ecr-public:GetAuthorizationToken",
                        "sts:GetServiceBearerToken",
                        "xray:PutTraceSegments",
                        "xray:PutTelemetryRecords",
                        "xray:GetSamplingRules",
                        "xray:GetSamplingTargets",
                    ],
                    resources=["*"],
                ),
                iam.PolicyStatement(
                    sid="Metrics",
                    effect=allow,
                    actions=["cloudwatch:PutMetricData"],
                    resources=["*"],
                    conditions={"StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}},
                ),
            ],
        )
        policy.attach_to_role(role)

        h = agentcore.CfnHarness
        harness = agentcore.CfnHarness(
            self,
            "Harness",
            harness_name=HARNESS_NAME,
            execution_role_arn=role.role_arn,
            model=h.HarnessModelConfigurationProperty(
                lite_llm_model_config=h.HarnessLiteLlmModelConfigProperty(
                    model_id="openai/scripted-stand-in",
                    api_base=model_url.url,
                    max_tokens=256,
                    additional_params={"api_key": "unused"},
                )
            ),
            system_prompt=[h.HarnessSystemContentBlockProperty(text=SYSTEM_PROMPT)],
            tools=[
                h.HarnessToolProperty(
                    type="agentcore_gateway",
                    name=GATEWAY_TOOL_NAME,
                    config=h.HarnessToolConfigurationProperty(
                        agent_core_gateway=h.HarnessAgentCoreGatewayConfigProperty(
                            gateway_arn=gateway_arn,
                            outbound_auth=h.HarnessGatewayOutboundAuthProperty(aws_iam={}),
                        )
                    ),
                )
            ],
            allowed_tools=[f"@{GATEWAY_TOOL_NAME}"],
            memory=h.HarnessMemoryConfigurationProperty(disabled={}),
            max_iterations=4,
            max_tokens=256,
            timeout_seconds=60,
            tags=[CfnTag(key="project", value="modisa")],
        )
        harness.node.add_dependency(policy)
        CfnOutput(self, "HarnessArn", value=harness.attr_arn)
        CfnOutput(self, "ModelFunctionName", value=model.function_name)

        # The same browser API as the real stack, pointed at the stand-in harness.
        api = InvokeApi(
            self,
            "Invoke",
            name_prefix=API_PREFIX,
            harness_arn=harness.attr_arn,
            harness_name=HARNESS_NAME,
            gateway_url=inputs.gateway_url,
            guardrail_id=inputs.guardrail_id,
            guardrail_arn=inputs.guardrail_arn,
            guardrail_version=inputs.guardrail_version,
            user_pool_id=inputs.user_pool_id,
            client_id=inputs.client_id,
            table_names=inputs.table_names,
            approve_function=inputs.approve_function,
            decline_function=inputs.decline_function,
            allowed_origins=inputs.allowed_origins,
        )
        CfnOutput(self, "StandinInvokeUrl", value=api.url.url)

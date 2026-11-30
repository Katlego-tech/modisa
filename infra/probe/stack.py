"""The identity probe stack: a throwaway Gateway, target, interceptor and harness.

It answers one question with evidence: how does the signed-in technician's identity reach a Lambda
target behind an AgentCore Gateway, when the agent is an AgentCore harness? Deploy it, run
`python -m infra.probe_identity`, record the output, then destroy it. Nothing in it touches the
Modisa tables.
"""

# pyright: reportArgumentType=false
# (jsii stubs differ from IPrincipal/IRole only in parameter names)
from __future__ import annotations

from pathlib import Path
from typing import Any

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct

PROBE_CODE = Path(__file__).resolve().parent
GATEWAY_NAME = "modisa-probe-gw"
HARNESS_NAME = "modisa_probe"
HARNESS_GATEWAY_TOOL = "probe-gw"
TARGET_NAME = "probe"
PROPAGATED_HEADERS = ["x-modisa-identity", "x-probe-headers"]

WHOAMI_TOOL: dict[str, Any] = {
    "name": "whoami",
    "description": "Identity probe: report what the target received.",
    "input_schema": {
        "type": "object",
        "properties": {
            "note": {"type": "string", "description": "free text"},
            "technician_id": {
                "type": "string",
                "description": "a forged identity argument, which a target must never trust",
            },
        },
        "required": ["note"],
    },
}


class ProbeStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        code = lambda_.Code.from_asset(str(PROBE_CODE), exclude=["*.pyc", "__pycache__"])

        echo = self._function("echo", "echo.handler", code)
        interceptor = self._function("interceptor", "interceptor.handler", code)
        model = self._function("scripted-model", "scripted_model.handler", code)
        model_url = model.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        partition, region, account = self.partition, self.region, self.account
        agentcore_arn = f"arn:{partition}:bedrock-agentcore:{region}:{account}"
        gateway_role = iam.Role(
            self,
            "GatewayRole",
            role_name="modisa-probe-gateway-role",
            assumed_by=iam.ServicePrincipal(
                "bedrock-agentcore.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": account},
                    "ArnLike": {"aws:SourceArn": f"{agentcore_arn}:gateway/*"},
                },
            ),
        )
        gateway_policy = iam.Policy(
            self,
            "GatewayInvoke",
            statements=[
                iam.PolicyStatement(
                    actions=["lambda:InvokeFunction"],
                    resources=[echo.function_arn, interceptor.function_arn],
                )
            ],
        )
        gateway_role.attach_inline_policy(gateway_policy)

        gateway = agentcore.CfnGateway(
            self,
            "Gateway",
            name=GATEWAY_NAME,
            protocol_type="MCP",
            authorizer_type="AWS_IAM",
            role_arn=gateway_role.role_arn,
            description="Modisa identity probe gateway (temporary)",
            interceptor_configurations=[
                agentcore.CfnGateway.GatewayInterceptorConfigurationProperty(
                    interceptor=agentcore.CfnGateway.InterceptorConfigurationProperty(
                        lambda_=agentcore.CfnGateway.LambdaInterceptorConfigurationProperty(
                            arn=interceptor.function_arn
                        )
                    ),
                    interception_points=["REQUEST"],
                    input_configuration=agentcore.CfnGateway.InterceptorInputConfigurationProperty(
                        pass_request_headers=True
                    ),
                )
            ],
        )
        gateway.node.add_dependency(gateway_policy)

        agentcore.CfnGatewayTarget(
            self,
            "Target",
            gateway_identifier=gateway.attr_gateway_identifier,
            name=TARGET_NAME,
            description="Identity probe target",
            credential_provider_configurations=[{"credentialProviderType": "GATEWAY_IAM_ROLE"}],
            target_configuration={
                "mcp": {
                    "lambda": {
                        "lambdaArn": echo.function_arn,
                        "toolSchema": {
                            "inlinePayload": [
                                {
                                    "name": WHOAMI_TOOL["name"],
                                    "description": WHOAMI_TOOL["description"],
                                    "inputSchema": WHOAMI_TOOL["input_schema"],
                                }
                            ]
                        },
                    }
                }
            },
            metadata_configuration={"allowedRequestHeaders": PROPAGATED_HEADERS},
        )

        harness_role = iam.Role(
            self,
            "HarnessRole",
            role_name="modisa-probe-harness-exec",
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
        runtime_logs = (
            f"arn:{partition}:logs:{region}:{account}:log-group:/aws/bedrock-agentcore/runtimes/*"
        )
        harness_policy = iam.Policy(
            self,
            "HarnessPolicy",
            statements=[
                iam.PolicyStatement(
                    actions=["bedrock-agentcore:InvokeGateway"],
                    resources=[gateway.attr_gateway_arn],
                ),
                iam.PolicyStatement(
                    actions=["logs:CreateLogGroup", "logs:DescribeLogStreams"],
                    resources=[runtime_logs],
                ),
                iam.PolicyStatement(
                    actions=["logs:DescribeLogGroups"],
                    resources=[f"arn:{partition}:logs:{region}:{account}:log-group:*"],
                ),
                iam.PolicyStatement(
                    actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                    resources=[f"{runtime_logs}:log-stream:*"],
                ),
                iam.PolicyStatement(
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
                # These actions accept no resource ARN (AWS service authorization reference).
                iam.PolicyStatement(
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
                    actions=["cloudwatch:PutMetricData"],
                    resources=["*"],
                    conditions={"StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}},
                ),
            ],
        )
        harness_role.attach_inline_policy(harness_policy)

        harness = agentcore.CfnHarness(
            self,
            "Harness",
            harness_name=HARNESS_NAME,
            execution_role_arn=harness_role.role_arn,
            model={
                "liteLlmModelConfig": {
                    "modelId": "openai/scripted-probe",
                    "apiBase": model_url.url,
                    "maxTokens": 256,
                    "additionalParams": {"api_key": "unused"},
                }
            },
            system_prompt=[{"text": "Identity probe. Call the whoami tool once, then stop."}],
            tools=[
                {
                    "type": "agentcore_gateway",
                    "name": HARNESS_GATEWAY_TOOL,
                    "config": {
                        "agentCoreGateway": {
                            "gatewayArn": gateway.attr_gateway_arn,
                            "outboundAuth": {"awsIam": {}},
                        }
                    },
                }
            ],
            allowed_tools=[f"@{HARNESS_GATEWAY_TOOL}"],
            memory={"disabled": {}},
            max_iterations=4,
            max_tokens=256,
            timeout_seconds=60,
            tags=[{"key": "project", "value": "modisa"}],
        )
        harness.node.add_dependency(harness_policy)

        CfnOutput(self, "GatewayUrl", value=gateway.attr_gateway_url)
        CfnOutput(self, "GatewayArn", value=gateway.attr_gateway_arn)
        CfnOutput(self, "HarnessArn", value=harness.attr_arn)
        CfnOutput(self, "EchoFunctionName", value=echo.function_name)
        CfnOutput(self, "InterceptorFunctionName", value=interceptor.function_name)

    def _function(self, name: str, handler: str, code: lambda_.Code) -> lambda_.Function:
        function_name = f"modisa-probe-{name}"
        log_group = logs.LogGroup(
            self,
            f"{name}-logs",
            log_group_name=f"/aws/lambda/{function_name}",
            retention=logs.RetentionDays.ONE_DAY,
            removal_policy=RemovalPolicy.DESTROY,
        )
        role = iam.Role(
            self,
            f"{name}-role",
            role_name=f"modisa-probe-fn-{name}",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
        )
        role.attach_inline_policy(
            iam.Policy(
                self,
                f"{name}-logs-policy",
                statements=[
                    iam.PolicyStatement(
                        actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                        resources=[log_group.log_group_arn],
                    )
                ],
            )
        )
        return lambda_.Function(
            self,
            name,
            function_name=function_name,
            runtime=lambda_.Runtime.PYTHON_3_13,
            architecture=lambda_.Architecture.ARM_64,
            handler=handler,
            code=code,
            role=role,
            log_group=log_group,
            timeout=Duration.seconds(10),
            memory_size=128,
        )

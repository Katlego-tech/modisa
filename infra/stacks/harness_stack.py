"""The AgentCore harness: definition from data, a scoped execution role, guardrail attached."""

# pyright: reportArgumentType=false
# (jsii stubs differ from IPrincipal/IRole only in parameter names)
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_cdk import CfnOutput, CfnTag, Stack
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_iam as iam
from constructs import Construct

DEFINITION = Path(__file__).resolve().parents[1] / "harness" / "modisa.json"
GEO_PREFIXES = ("eu", "us", "apac", "global", "jp", "au", "ca")


def load_definition() -> dict[str, Any]:
    return json.loads(DEFINITION.read_text())


def base_model_id(model_id: str) -> str:
    head, _, rest = model_id.partition(".")
    return rest if head in GEO_PREFIXES and rest else model_id


class HarnessStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        gateway: agentcore.CfnGateway,
        guardrail: bedrock.CfnGuardrail,
        guardrail_version: bedrock.CfnGuardrailVersion,
        model_id: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        definition = load_definition()
        account, region, partition = self.account, self.region, self.partition
        agentcore_arn = f"arn:{partition}:bedrock-agentcore:{region}:{account}"
        logs_arn = f"arn:{partition}:logs:{region}:{account}:log-group"
        runtime_logs = f"{logs_arn}:/aws/bedrock-agentcore/runtimes/*"

        role = iam.Role(
            self,
            "ExecutionRole",
            role_name="modisa-harness-exec",
            assumed_by=iam.ServicePrincipal(
                "bedrock-agentcore.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": account},
                    # The harness runs on a Runtime it creates, named harness_<name>, and that
                    # Runtime assumes this role too; harness/* alone fails role validation.
                    "ArnLike": {
                        "aws:SourceArn": [
                            f"{agentcore_arn}:harness/{definition['harnessName']}-*",
                            f"{agentcore_arn}:runtime/harness_{definition['harnessName']}-*",
                        ]
                    },
                },
            ),
        )
        allow = iam.Effect.ALLOW
        statements = [
            iam.PolicyStatement(
                sid="BedrockModel",
                effect=allow,
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=[
                    f"arn:{partition}:bedrock:{region}:{account}:inference-profile/{model_id}",
                    f"arn:{partition}:bedrock:*::foundation-model/{base_model_id(model_id)}*",
                ],
            ),
            iam.PolicyStatement(
                sid="ApplyGuardrail",
                effect=allow,
                actions=["bedrock:ApplyGuardrail"],
                resources=[guardrail.attr_guardrail_arn],
            ),
            iam.PolicyStatement(
                sid="InvokeGateway",
                effect=allow,
                actions=["bedrock-agentcore:InvokeGateway"],
                resources=[gateway.attr_gateway_arn],
            ),
            iam.PolicyStatement(
                sid="RuntimeLogGroups",
                effect=allow,
                actions=["logs:CreateLogGroup", "logs:DescribeLogStreams"],
                resources=[f"{logs_arn}:/aws/bedrock-agentcore/runtimes/*"],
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
                ],
                resources=[
                    f"{agentcore_arn}:workload-identity-directory/default",
                    f"{agentcore_arn}:workload-identity-directory/default/"
                    "workload-identity/harness_modisa-*",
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
        ]
        policy = iam.Policy(self, "ExecutionPolicy", statements=statements)
        policy.attach_to_role(role)

        confirm = definition["confirmTool"]
        harness = agentcore.CfnHarness(
            self,
            "Harness",
            harness_name=definition["harnessName"],
            execution_role_arn=role.role_arn,
            model=agentcore.CfnHarness.HarnessModelConfigurationProperty(
                bedrock_model_config=agentcore.CfnHarness.HarnessBedrockModelConfigProperty(
                    model_id=model_id,
                    max_tokens=definition["modelMaxTokens"],
                    api_format="converse_stream",
                    # Free-form JSON: keys stay camelCase in the template.
                    additional_params={
                        "guardrailConfig": {
                            "guardrailIdentifier": guardrail.attr_guardrail_id,
                            "guardrailVersion": guardrail_version.attr_version,
                            "trace": definition["guardrailTrace"],
                        }
                    },
                )
            ),
            system_prompt=[
                agentcore.CfnHarness.HarnessSystemContentBlockProperty(text=block["text"])
                for block in definition["systemPrompt"]
            ],
            tools=[
                agentcore.CfnHarness.HarnessToolProperty(
                    type="agentcore_gateway",
                    name=definition["gatewayToolName"],
                    config=agentcore.CfnHarness.HarnessToolConfigurationProperty(
                        agent_core_gateway=agentcore.CfnHarness.HarnessAgentCoreGatewayConfigProperty(
                            gateway_arn=gateway.attr_gateway_arn,
                            outbound_auth=agentcore.CfnHarness.HarnessGatewayOutboundAuthProperty(
                                aws_iam={}
                            ),
                        )
                    ),
                ),
                agentcore.CfnHarness.HarnessToolProperty(
                    type="inline_function",
                    name=confirm["name"],
                    config=agentcore.CfnHarness.HarnessToolConfigurationProperty(
                        inline_function=agentcore.CfnHarness.HarnessInlineFunctionConfigProperty(
                            description=confirm["description"],
                            input_schema=confirm["inputSchema"],
                        )
                    ),
                ),
            ],
            allowed_tools=definition["allowedTools"],
            memory=agentcore.CfnHarness.HarnessMemoryConfigurationProperty(disabled={}),
            max_iterations=definition["maxIterations"],
            max_tokens=definition["maxTokens"],
            timeout_seconds=definition["timeoutSeconds"],
            tags=[CfnTag(key="project", value="modisa")],
        )
        self.harness = harness
        harness.node.add_dependency(policy)
        CfnOutput(self, "HarnessArn", value=harness.attr_arn)
        CfnOutput(self, "HarnessId", value=harness.attr_harness_id)
        CfnOutput(self, "HarnessExecutionRoleArn", value=role.role_arn)
        CfnOutput(self, "ModelId", value=model_id)

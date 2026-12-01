"""The AgentCore harness: definition from data, a scoped execution role, the model as configuration.

Bedrock (default): the guardrail is attached to every model call through `guardrailConfig`.
Token Factory: an OpenAI-compatible endpoint reached through the LiteLLM model config; the key is
an AgentCore Identity API key credential provider created outside this template, and the invoke
function checks the model's text with ApplyGuardrail instead (no guardrail rides on the call).
"""

# pyright: reportArgumentType=false
# (jsii stubs differ from IPrincipal/IRole only in parameter names)
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aws_cdk import CfnOutput, CfnTag, Stack
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_iam as iam
from constructs import Construct

from infra.config import MODEL_PROVIDERS, NEBIUS_BASE_URL

DEFINITION = Path(__file__).resolve().parents[1] / "harness" / "modisa.json"
GEO_PREFIXES = ("eu", "us", "apac", "global", "jp", "au", "ca")


def load_definition() -> dict[str, Any]:
    return json.loads(DEFINITION.read_text())


# The form CloudFormation accepts for a harness model's ApiKeyArn: an AgentCore Identity API key
# credential provider in the token vault. A Secrets Manager secret ARN is not accepted there.
_KEY_ARN = re.compile(
    r"^arn:(?P<partition>aws(-[^:]+)?):bedrock-agentcore:(?P<region>[a-z0-9-]+):"
    r"(?P<account>[0-9]{12}):token-vault/(?P<vault>[a-zA-Z0-9-.]+)/"
    r"apikeycredentialprovider/(?P<name>[a-zA-Z0-9-.]+)$"
)
_KEY_NAME = re.compile(r"^[a-zA-Z0-9-.]{1,128}$")


def base_model_id(model_id: str) -> str:
    head, _, rest = model_id.partition(".")
    return rest if head in GEO_PREFIXES and rest else model_id


@dataclass(frozen=True)
class KeyRef:
    """Where the model API key lives: one AgentCore Identity API key credential provider."""

    partition: str
    region: str
    account: str
    vault: str
    name: str

    @property
    def arn(self) -> str:
        return (
            f"arn:{self.partition}:bedrock-agentcore:{self.region}:{self.account}:"
            f"token-vault/{self.vault}/apikeycredentialprovider/{self.name}"
        )


def resolve_key(value: str | None, *, partition: str, region: str, account: str) -> KeyRef:
    """A provider name (the ARN is built in this stack's account and region) or a full ARN."""
    if not value:
        raise ValueError(
            "modisa:modelProvider=token-factory needs modisa:modelApiKeyProvider: the name or ARN "
            "of the AgentCore Identity API key credential provider that holds the key"
        )
    match = _KEY_ARN.fullmatch(value)
    if match is not None:
        return KeyRef(
            match["partition"], match["region"], match["account"], match["vault"], match["name"]
        )
    if value.startswith("arn:") or not _KEY_NAME.fullmatch(value):
        raise ValueError(
            "modisa:modelApiKeyProvider must name an AgentCore Identity API key credential "
            "provider, by name or by its ARN (...:token-vault/<vault>/apikeycredentialprovider/"
            "<name>), never a key value or a Secrets Manager ARN"
        )
    return KeyRef(partition, region, account, "default", value)


def key_read_statements(
    key: KeyRef, workload_identity_arns: list[str]
) -> list[iam.PolicyStatement]:
    """Read access to one API key credential provider, as the harness security guide lists it."""
    where = f"{key.region}:{key.account}"
    vault = f"arn:{key.partition}:bedrock-agentcore:{where}:token-vault/{key.vault}"
    secret = f"arn:{key.partition}:secretsmanager:{where}:secret"
    return [
        iam.PolicyStatement(
            sid="ModelApiKeyTokenVault",
            effect=iam.Effect.ALLOW,
            actions=["bedrock-agentcore:GetResourceApiKey"],
            resources=[vault, *workload_identity_arns],
        ),
        iam.PolicyStatement(
            sid="ModelApiKeyProvider",
            effect=iam.Effect.ALLOW,
            actions=["bedrock-agentcore:GetResourceApiKey"],
            resources=[key.arn],
        ),
        iam.PolicyStatement(
            sid="ModelApiKeySecret",
            effect=iam.Effect.ALLOW,
            actions=["secretsmanager:GetSecretValue"],
            # AgentCore Identity keeps the key in a service-named secret; -* is the random suffix.
            resources=[f"{secret}:bedrock-agentcore-identity!{key.vault}/apikey/{key.name}-*"],
        ),
    ]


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
        model_provider: str = "bedrock",
        model_api_key_provider: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        if model_provider not in MODEL_PROVIDERS:
            raise ValueError(
                f"modisa:modelProvider must be one of {', '.join(MODEL_PROVIDERS)}, "
                f"not {model_provider!r}"
            )
        if model_provider == "token-factory" and "/" not in model_id:
            raise ValueError(
                "modisa:modelId must be a Token Factory model id (<org>/<model>, for example "
                "deepseek-ai/DeepSeek-V4-Pro-0813) when the provider is token-factory, "
                f"not {model_id!r}"
            )
        self.model_provider = model_provider
        definition = load_definition()
        account, region, partition = self.account, self.region, self.partition
        key = (
            None
            if model_provider == "bedrock"
            else resolve_key(
                model_api_key_provider, partition=partition, region=region, account=account
            )
        )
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
        workload_identity = [
            f"{agentcore_arn}:workload-identity-directory/default",
            f"{agentcore_arn}:workload-identity-directory/default/"
            "workload-identity/harness_modisa-*",
        ]
        if key is None:
            model_statements = [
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
            ]
        else:
            model_statements = key_read_statements(key, workload_identity)
        statements = [
            *model_statements,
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
                resources=workload_identity,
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

        h = agentcore.CfnHarness
        if key is None:
            harness_model_id = model_id
            model = h.HarnessModelConfigurationProperty(
                bedrock_model_config=h.HarnessBedrockModelConfigProperty(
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
            )
        else:
            # LiteLLM's openai/ prefix speaks the OpenAI Chat Completions API to api_base. The
            # harness fetches the key from AgentCore Identity at call time; it is never in the
            # template. No guardrailConfig: that is a Bedrock Converse parameter.
            harness_model_id = f"openai/{model_id}"
            model = h.HarnessModelConfigurationProperty(
                lite_llm_model_config=h.HarnessLiteLlmModelConfigProperty(
                    model_id=harness_model_id,
                    api_base=NEBIUS_BASE_URL,
                    api_key_arn=key.arn,
                    max_tokens=definition["modelMaxTokens"],
                )
            )
        confirm = definition["confirmTool"]
        harness = agentcore.CfnHarness(
            self,
            "Harness",
            harness_name=definition["harnessName"],
            execution_role_arn=role.role_arn,
            model=model,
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
        CfnOutput(self, "ModelId", value=harness_model_id)
        CfnOutput(self, "ModelProvider", value=model_provider)

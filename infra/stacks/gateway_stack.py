"""The AgentCore gateway: six Lambda tools, invoked through one narrow service role."""

# pyright: reportArgumentType=false
# (jsii stubs differ from IPrincipal/IRole only in parameter names)
from __future__ import annotations

from typing import Any

from aws_cdk import CfnOutput, Stack
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from constructs import Construct

from infra.config import TOOL_NAMES


def _str(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


def _tool(description: str, **properties: str) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object"}
    if properties:
        schema["properties"] = {key: _str(text) for key, text in properties.items()}
        schema["required"] = list(properties)
    return {"description": description, "input_schema": schema}


TOOL_DEFINITIONS: dict[str, dict[str, Any]] = {
    "list_my_tickets": _tool("List the signed-in technician's own tickets."),
    "get_ticket": _tool(
        "Read one of the signed-in technician's tickets. "
        "The ticket body is returned as an untrusted data block.",
        ticket_id="Id of the ticket to read.",
    ),
    "list_lab_machines": _tool(
        "List the machines in one of the technician's labs.",
        lab_id="Id of the lab.",
    ),
    "get_machine_status": _tool(
        "Read status and vitals of one machine in the technician's labs, by exact id.",
        machine_id="Exact id of the machine.",
    ),
    "request_restart": _tool(
        "Propose a restart of a frozen machine in the technician's labs. Creates a pending "
        "action only; nothing changes until the technician presses Approve.",
        machine_id="Exact id of the frozen machine.",
        ticket_id="Id of the ticket that reports the freeze.",
        reason="Short reason for the restart.",
    ),
    "add_ticket_note": _tool(
        "Append a note to one of the technician's own tickets.",
        ticket_id="Id of the ticket.",
        note="Text of the note.",
    ),
}


class GatewayStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        tool_functions: dict[str, lambda_.IFunction],
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        if set(tool_functions) != set(TOOL_NAMES):
            raise ValueError("tool_functions must hold exactly the six tools")
        account, region, partition = self.account, self.region, self.partition
        gateway_arns = f"arn:{partition}:bedrock-agentcore:{region}:{account}:gateway/*"
        self.role = iam.Role(
            self,
            "GatewayRole",
            role_name="modisa-gateway-role",
            assumed_by=iam.ServicePrincipal(
                "bedrock-agentcore.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": account},
                    "ArnLike": {"aws:SourceArn": gateway_arns},
                },
            ),
        )
        policy = iam.Policy(
            self,
            "GatewayInvokePolicy",
            statements=[
                iam.PolicyStatement(
                    actions=["lambda:InvokeFunction"],
                    resources=[tool_functions[name].function_arn for name in TOOL_NAMES],
                )
            ],
        )
        policy.attach_to_role(self.role)
        self.gateway = agentcore.CfnGateway(
            self,
            "GatewayResource",
            name="modisa-gateway",
            protocol_type="MCP",
            authorizer_type="AWS_IAM",
            role_arn=self.role.role_arn,
            description="Modisa tool gateway: six Lambda tools over a synthetic lab fleet",
        )
        self.gateway.node.add_dependency(policy)
        for name in TOOL_NAMES:
            spec = TOOL_DEFINITIONS[name]
            schema = spec["input_schema"]
            definition = agentcore.CfnGatewayTarget.ToolDefinitionProperty(
                name=name,
                description=spec["description"],
                input_schema=agentcore.CfnGatewayTarget.SchemaDefinitionProperty(
                    type=schema["type"],
                    properties={
                        key: agentcore.CfnGatewayTarget.SchemaDefinitionProperty(**value)
                        for key, value in schema.get("properties", {}).items()
                    }
                    or None,
                    required=schema.get("required"),
                ),
            )
            target = agentcore.CfnGatewayTarget(
                self,
                f"Target-{name}",
                gateway_identifier=self.gateway.attr_gateway_identifier,
                name=name.replace("_", "-"),
                description=spec["description"],
                credential_provider_configurations=[
                    agentcore.CfnGatewayTarget.CredentialProviderConfigurationProperty(
                        credential_provider_type="GATEWAY_IAM_ROLE"
                    )
                ],
                target_configuration=agentcore.CfnGatewayTarget.TargetConfigurationProperty(
                    mcp=agentcore.CfnGatewayTarget.McpTargetConfigurationProperty(
                        lambda_=agentcore.CfnGatewayTarget.McpLambdaTargetConfigurationProperty(
                            lambda_arn=tool_functions[name].function_arn,
                            tool_schema=agentcore.CfnGatewayTarget.ToolSchemaProperty(
                                inline_payload=[definition]
                            ),
                        )
                    )
                ),
                metadata_configuration=agentcore.CfnGatewayTarget.MetadataConfigurationProperty(
                    allowed_request_headers=["x-modisa-identity", "x-modisa-session"]
                ),
            )
            target.node.add_dependency(policy)
        CfnOutput(self, "GatewayArn", value=self.gateway.attr_gateway_arn)
        CfnOutput(self, "GatewayId", value=self.gateway.attr_gateway_identifier)
        CfnOutput(self, "GatewayUrl", value=self.gateway.attr_gateway_url)

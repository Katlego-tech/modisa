"""The gateway exposes exactly the six tools and invokes only their functions."""

from __future__ import annotations

import json
from typing import Any

from aws_cdk import assertions

from infra.config import TOOL_NAMES, function_name
from tests.infra.conftest import actions, resource_list, role_statements


def _targets(template: assertions.Template) -> list[dict[str, Any]]:
    return [
        t["Properties"]
        for t in template.find_resources("AWS::BedrockAgentCore::GatewayTarget").values()
    ]


def _tools(target: dict[str, Any]) -> list[dict[str, Any]]:
    return target["TargetConfiguration"]["Mcp"]["Lambda"]["ToolSchema"]["InlinePayload"]


def test_gateway_has_six_lambda_targets(gateway_template: assertions.Template) -> None:
    targets = _targets(gateway_template)
    assert len(targets) == 6
    names = [tool["Name"] for t in targets for tool in _tools(t)]
    assert sorted(names) == sorted(TOOL_NAMES)
    text = json.dumps(targets)
    for word in ("approve_action", "decline_action", "approve", "decline"):
        assert word not in text
    for t in targets:
        for tool in _tools(t):
            props = tool["InputSchema"].get("Properties", {})
            assert not {"technician_id", "identity", "actor_id"} & set(props)


def test_gateway_targets_use_function_roles_not_shared_role(
    gateway_template: assertions.Template, functions_template: assertions.Template
) -> None:
    roles = role_statements(gateway_template)
    statements = roles["modisa-gateway-role"]
    assert len(statements) == 1
    assert actions(statements[0]) == ["lambda:InvokeFunction"]
    assert len(resource_list(statements[0])) == 6
    assert "approve" not in json.dumps(statements[0]).lower()
    for t in _targets(gateway_template):
        assert t["CredentialProviderConfigurations"] == [
            {"CredentialProviderType": "GATEWAY_IAM_ROLE"}
        ]
    fns = functions_template.find_resources("AWS::Lambda::Function")
    tool_roles = [
        json.dumps(f["Properties"]["Role"], sort_keys=True)
        for f in fns.values()
        if f["Properties"]["FunctionName"] in {function_name(n) for n in TOOL_NAMES}
    ]
    assert len(tool_roles) == 6
    assert len(set(tool_roles)) == 6
    assert all("modisa-gateway-role" not in r for r in tool_roles)


def test_gateway_inbound_auth_is_iam(gateway_template: assertions.Template) -> None:
    gateway_template.has_resource_properties(
        "AWS::BedrockAgentCore::Gateway",
        {"AuthorizerType": "AWS_IAM", "ProtocolType": "MCP", "Name": "modisa-gateway"},
    )


def test_gateway_role_trust_is_scoped_to_account(gateway_template: assertions.Template) -> None:
    roles = gateway_template.find_resources("AWS::IAM::Role")
    assert len(roles) == 1
    stmt = next(iter(roles.values()))["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]
    assert stmt["Principal"] == {"Service": "bedrock-agentcore.amazonaws.com"}
    assert "aws:SourceAccount" in stmt["Condition"]["StringEquals"]
    assert "aws:SourceArn" in stmt["Condition"]["ArnLike"]


def test_targets_propagate_only_identity_and_session_headers(
    gateway_template: assertions.Template,
) -> None:
    for target in _targets(gateway_template):
        assert target["MetadataConfiguration"] == {
            "AllowedRequestHeaders": ["x-modisa-identity", "x-modisa-session"]
        }


def test_only_tool_functions_get_cognito_settings(functions_template: assertions.Template) -> None:
    fns = functions_template.find_resources("AWS::Lambda::Function")
    for fn in fns.values():
        env = fn["Properties"]["Environment"]["Variables"]
        is_tool = fn["Properties"]["FunctionName"] in {function_name(n) for n in TOOL_NAMES}
        assert ("COGNITO_USER_POOL_ID" in env) is is_tool
        assert ("COGNITO_APP_CLIENT_ID" in env) is is_tool

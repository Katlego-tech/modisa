"""The harness definition: two tools, a guardrail with trace, a scoped execution role."""

from __future__ import annotations

import json
from typing import Any

from aws_cdk import assertions

from infra.stacks.harness_stack import base_model_id
from tests.infra.conftest import actions, resource_list, role_statements

MODEL_ID = "eu.anthropic.claude-sonnet-5-5"


def _harness(template: assertions.Template) -> dict[str, Any]:
    found = template.find_resources("AWS::BedrockAgentCore::Harness")
    assert len(found) == 1
    return next(iter(found.values()))["Properties"]


def test_harness_lists_only_gateway_and_confirm_tools(
    harness_template: assertions.Template,
) -> None:
    props = _harness(harness_template)
    tools = props["Tools"]
    assert len(tools) == 2
    assert sorted(t["Type"] for t in tools) == ["agentcore_gateway", "inline_function"]
    inline = next(t for t in tools if t["Type"] == "inline_function")
    assert inline["Name"] == "confirm_with_technician"
    assert props["AllowedTools"] == ["@modisa-gateway", "@confirm_with_technician"]


def test_harness_guardrail_config_present_with_trace(
    harness_template: assertions.Template,
) -> None:
    model = _harness(harness_template)["Model"]["BedrockModelConfig"]
    cfg = model["AdditionalParams"]["guardrailConfig"]
    assert cfg["guardrailIdentifier"]
    assert cfg["guardrailVersion"]
    assert cfg["trace"] == "enabled"


def test_harness_role_allows_apply_guardrail(harness_template: assertions.Template) -> None:
    statements = role_statements(harness_template)["modisa-harness-exec"]
    guard = [st for st in statements if "bedrock:ApplyGuardrail" in actions(st)]
    assert len(guard) == 1
    assert guard[0]["Effect"] == "Allow"
    assert "*" not in resource_list(guard[0])
    assert "Guardrail" in json.dumps(guard[0]["Resource"])


def test_harness_limits_are_explicit(harness_template: assertions.Template) -> None:
    props = _harness(harness_template)
    assert props["MaxIterations"] == 12
    assert props["MaxTokens"] == 2048
    assert props["TimeoutSeconds"] == 120
    assert props["Memory"] == {"Disabled": {}}
    tool_cfg = next(t for t in props["Tools"] if t["Type"] == "inline_function")
    assert "pending_action_id" in tool_cfg["Config"]["InlineFunction"]["InputSchema"]["properties"]


def test_harness_model_permission_is_not_wildcard(harness_template: assertions.Template) -> None:
    statements = role_statements(harness_template)["modisa-harness-exec"]
    invoke = [st for st in statements if "bedrock:InvokeModel" in actions(st)]
    assert len(invoke) == 1
    assert "*" not in resource_list(invoke[0])
    assert MODEL_ID in json.dumps(invoke[0]["Resource"])


def test_base_model_id_strips_geo_prefix() -> None:
    assert base_model_id("eu.anthropic.claude-sonnet-5-5") == "anthropic.claude-sonnet-5-5"
    assert base_model_id("eu.anthropic.claude-sonnet-4-6") == "anthropic.claude-sonnet-4-6"
    assert base_model_id("eu.amazon.nova-2-lite-v1:0") == "amazon.nova-2-lite-v1:0"
    assert base_model_id("anthropic.claude-sonnet-5-5") == "anthropic.claude-sonnet-5-5"


def test_harness_role_trust_covers_harness_and_its_runtime(
    harness_template: assertions.Template,
) -> None:
    # The harness runs on a Runtime named harness_<name>, which assumes the role as well; a trust
    # condition naming harness/* alone fails the service's role validation.
    roles = harness_template.find_resources("AWS::IAM::Role")
    (role,) = [r for r in roles.values() if r["Properties"]["RoleName"] == "modisa-harness-exec"]
    (statement,) = role["Properties"]["AssumeRolePolicyDocument"]["Statement"]
    assert statement["Principal"] == {"Service": "bedrock-agentcore.amazonaws.com"}
    condition = statement["Condition"]
    assert "aws:SourceAccount" in condition["StringEquals"]
    arns = json.dumps(condition["ArnLike"]["aws:SourceArn"])
    assert ":harness/modisa-*" in arns
    assert ":runtime/harness_modisa-*" in arns

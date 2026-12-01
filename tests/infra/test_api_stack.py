"""The browser API stack: a narrow role and a streaming Function URL."""

from __future__ import annotations

import json
from typing import Any

from aws_cdk import assertions

from tests.infra.conftest import actions, as_list, find_stack, role_statements


def _template(infra_app: Any) -> assertions.Template:
    return assertions.Template.from_stack(find_stack(infra_app, "api"))


def test_invoke_role_least_privilege(infra_app: Any) -> None:
    template = _template(infra_app)
    statements = role_statements(template)["modisa-fn-invoke"]
    granted: dict[str, set[str]] = {}
    for st in statements:
        assert st["Effect"] == "Allow"
        for resource in as_list(st["Resource"]):
            assert resource != "*"
            text = json.dumps(resource)
            granted.setdefault(text, set()).update(actions(st))
    by_action: dict[str, set[str]] = {}
    for text, acts in granted.items():
        for act in acts:
            by_action.setdefault(act, set()).add(text)

    def grants(fragment: str) -> set[str]:
        return {a for text, acts in granted.items() if fragment in text for a in acts}

    assert grants("Technicians") == {"dynamodb:GetItem"}
    assert grants("Tickets") == {"dynamodb:Query", "dynamodb:GetItem"}
    assert grants("Machines") == {"dynamodb:Query"}
    assert grants("PendingActions") == {"dynamodb:GetItem", "dynamodb:UpdateItem"}
    assert grants("AuditLog") == {"dynamodb:PutItem", "dynamodb:Query"}
    assert grants("Sessions") == {
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:Query",
    }
    assert grants("modisa-harness") == {
        "bedrock-agentcore:InvokeHarness",
        "bedrock-agentcore:InvokeAgentRuntime",
    }
    assert grants("runtime/harness_modisa-") == {"bedrock-agentcore:InvokeAgentRuntime"}
    assert grants("modisa-guardrail") == {"bedrock:ApplyGuardrail"}
    assert grants("modisa-functions") == {"lambda:InvokeFunction"}
    assert len(by_action["lambda:InvokeFunction"]) == 2
    assert {"logs:CreateLogStream", "logs:PutLogEvents"} <= set(by_action)
    assert not any(a.endswith("*") for a in by_action)
    roles = template.find_resources("AWS::IAM::Role")
    assert not next(iter(roles.values()))["Properties"].get("ManagedPolicyArns")


def test_function_url_streams_with_cors_from_parameter(infra_app: Any) -> None:
    template = _template(infra_app)
    template.has_resource_properties(
        "AWS::Lambda::Url",
        {
            "AuthType": "NONE",
            "InvokeMode": "RESPONSE_STREAM",
            "Cors": {
                "AllowOrigins": ["http://localhost:5173"],
                "AllowMethods": ["GET", "POST"],
                "AllowHeaders": ["authorization", "content-type"],
                "MaxAge": 300,
            },
        },
    )
    template.has_output("InvokeFunctionUrl", {})
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "TableName": "modisa-Sessions",
            "TimeToLiveSpecification": {"AttributeName": "ttl", "Enabled": True},
            "BillingMode": "PAY_PER_REQUEST",
        },
    )


def test_exec_wrapper_set(infra_app: Any) -> None:
    template = _template(infra_app)
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "FunctionName": "modisa-invoke",
            "Timeout": 150,
            "MemorySize": 512,
            "Architectures": ["arm64"],
            "Runtime": "python3.13",
            "Environment": {
                "Variables": assertions.Match.object_like(
                    {
                        "AWS_LAMBDA_EXEC_WRAPPER": "/var/task/functions/stream_wrapper.sh",
                        "PYTHONUNBUFFERED": "1",
                    }
                )
            },
        },
    )


def test_bundled_boto3_matches_project_pin() -> None:
    # The Lambda must run the same boto3 the code and tests are written against.
    import tomllib
    from pathlib import Path

    from infra.bundling import RUNTIME_PACKAGES

    project = tomllib.loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text())
    pinned = {d.split("==")[0]: d for d in project["project"]["dependencies"] if "==" in d}
    assert pinned["boto3"] in RUNTIME_PACKAGES
    boto3_version = pinned["boto3"].split("==")[1]
    assert f"botocore=={boto3_version}" in RUNTIME_PACKAGES

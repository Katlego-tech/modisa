"""Fixtures and helpers: the app is synthesized once, offline, and templates are inspected."""

from __future__ import annotations

import json
from typing import Any

import pytest
from aws_cdk import App, Stack, assertions

from infra.app import build_app
from infra.config import STACK_NAMES


@pytest.fixture(scope="session")
def infra_app() -> App:
    # An empty bundling-stacks list skips asset bundling, so no network is needed.
    app = App(context={"aws:cdk:bundling-stacks": []})
    return build_app(app)


def find_stack(app: App, key: str) -> Stack:
    for child in app.node.children:
        if isinstance(child, Stack) and child.stack_name == STACK_NAMES[key]:
            return child
    raise LookupError(key)


@pytest.fixture(scope="session")
def functions_stack(infra_app: App) -> Stack:
    return find_stack(infra_app, "functions")


@pytest.fixture(scope="session")
def data_stack(infra_app: App) -> Stack:
    return find_stack(infra_app, "data")


@pytest.fixture(scope="session")
def data_template(data_stack: Stack) -> assertions.Template:
    return assertions.Template.from_stack(data_stack)


@pytest.fixture(scope="session")
def functions_template(infra_app: App) -> assertions.Template:
    return assertions.Template.from_stack(find_stack(infra_app, "functions"))


@pytest.fixture(scope="session")
def guardrail_template(infra_app: App) -> assertions.Template:
    return assertions.Template.from_stack(find_stack(infra_app, "guardrail"))


@pytest.fixture(scope="session")
def gateway_template(infra_app: App) -> assertions.Template:
    return assertions.Template.from_stack(find_stack(infra_app, "gateway"))


@pytest.fixture(scope="session")
def harness_template(infra_app: App) -> assertions.Template:
    return assertions.Template.from_stack(find_stack(infra_app, "harness"))


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def role_statements(template: assertions.Template) -> dict[str, list[dict[str, Any]]]:
    """Map each role name to the policy statements attached to it (inline or by Policy)."""
    resources: dict[str, Any] = template.to_json()["Resources"]
    names: dict[str, str] = {}
    out: dict[str, list[dict[str, Any]]] = {}
    for logical_id, res in resources.items():
        if res["Type"] == "AWS::IAM::Role":
            name = res["Properties"]["RoleName"]
            names[logical_id] = name
            out.setdefault(name, [])
            for policy in res["Properties"].get("Policies", []):
                out[name].extend(as_list(policy["PolicyDocument"]["Statement"]))
    for res in resources.values():
        if res["Type"] != "AWS::IAM::Policy":
            continue
        for role in res["Properties"].get("Roles", []):
            out[names[role["Ref"]]].extend(
                as_list(res["Properties"]["PolicyDocument"]["Statement"])
            )
    return out


def actions(statement: dict[str, Any]) -> list[str]:
    return [str(a) for a in as_list(statement.get("Action"))]


def resources_text(statement: dict[str, Any]) -> str:
    return json.dumps(statement.get("Resource"), sort_keys=True)


def resource_list(statement: dict[str, Any]) -> list[Any]:
    return as_list(statement.get("Resource"))

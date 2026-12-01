"""Least-privilege checks on the eight function roles and the data tables."""

from __future__ import annotations

import json

from aws_cdk import Stack, assertions

from infra.config import LOOKUP_TOOLS, TOOL_NAMES, role_name
from infra.stacks.data_stack import DataStack
from tests.infra.conftest import actions, resource_list, role_statements

WRITES = {"dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"}
READS = {"dynamodb:GetItem", "dynamodb:Query", "dynamodb:BatchGetItem", "dynamodb:Scan"}


def _logical_id(data_stack: Stack, key: str) -> str:
    assert isinstance(data_stack, DataStack)
    return data_stack.get_logical_id(data_stack.tables[key].node.default_child)  # type: ignore[arg-type]


def test_only_approve_role_can_write_machines(
    functions_template: assertions.Template, data_stack: Stack
) -> None:
    machines = _logical_id(data_stack, "machines")
    roles = role_statements(functions_template)
    for name, statements in roles.items():
        for st in statements:
            if st["Effect"] == "Allow" and WRITES & set(actions(st)) and machines in json.dumps(st):
                assert name == role_name("approve")
        if name == role_name("decline"):
            assert all(machines not in json.dumps(st) for st in statements)
    approve = roles[role_name("approve")]
    assert any(
        machines in json.dumps(st) and "dynamodb:UpdateItem" in actions(st) for st in approve
    )


def test_lookup_roles_are_read_only_on_data_tables(
    functions_template: assertions.Template, data_stack: Stack
) -> None:
    audit = _logical_id(data_stack, "audit_log")
    data_ids = [
        _logical_id(data_stack, k)
        for k in ("machines", "tickets", "technicians", "pending_actions")
    ]
    roles = role_statements(functions_template)
    for tool in LOOKUP_TOOLS:
        for st in roles[role_name(tool)]:
            acts = actions(st)
            if not any(a.startswith("dynamodb:") for a in acts):
                continue
            assert st["Effect"] == "Allow"
            if audit in json.dumps(st):
                assert acts == ["dynamodb:PutItem"]
                continue
            assert set(acts) <= READS
            assert any(i in json.dumps(st) for i in data_ids)


def test_no_wildcard_resource_in_function_roles(functions_template: assertions.Template) -> None:
    groups = functions_template.to_json()["Resources"]
    roles = role_statements(functions_template)
    assert set(roles) == {role_name(n) for n in (*TOOL_NAMES, "approve", "decline")}
    for statements in roles.values():
        for st in statements:
            assert all(not a.endswith("*") for a in actions(st))
            for res in resource_list(st):
                assert res != "*"
                if isinstance(res, str):
                    assert not res.endswith(":*")
            if "logs:PutLogEvents" in actions(st):
                # CDK's log group arn ends in ":*"; it must be the Fn::GetAtt of a log group.
                res = st["Resource"]
                assert isinstance(res, dict)
                logical_id, attr = res["Fn::GetAtt"]
                assert attr == "Arn"
                assert groups[logical_id]["Type"] == "AWS::Logs::LogGroup"


def test_pending_actions_ttl_enabled(data_template: assertions.Template) -> None:
    data_template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "TableName": "modisa-PendingActions",
            "TimeToLiveSpecification": {"AttributeName": "ttl", "Enabled": True},
        },
    )


def test_one_role_per_function(functions_template: assertions.Template) -> None:
    fns = functions_template.find_resources("AWS::Lambda::Function")
    assert len(fns) == 8
    role_refs = {json.dumps(f["Properties"]["Role"], sort_keys=True) for f in fns.values()}
    assert len(role_refs) == 8
    roles = functions_template.find_resources("AWS::IAM::Role")
    names = {r["Properties"]["RoleName"] for r in roles.values()}
    assert names == {role_name(n) for n in (*TOOL_NAMES, "approve", "decline")}
    for r in roles.values():
        assert not r["Properties"].get("ManagedPolicyArns")


def test_every_table_is_on_demand(data_template: assertions.Template) -> None:
    tables = data_template.find_resources("AWS::DynamoDB::Table")
    assert len(tables) == 5
    for t in tables.values():
        assert t["Properties"]["BillingMode"] == "PAY_PER_REQUEST"
        assert "PointInTimeRecoverySpecification" not in t["Properties"]


# The access table the tool code is built to, written out here independently of the stack.
EXPECTED_ACCESS: dict[str, dict[str, set[str]]] = {
    "list_my_tickets": {
        "technicians": {"GetItem"},
        "tickets": {"Query"},
        "audit_log": {"PutItem"},
    },
    "get_ticket": {
        "technicians": {"GetItem"},
        "tickets": {"GetItem"},
        "audit_log": {"PutItem"},
    },
    "list_lab_machines": {
        "technicians": {"GetItem"},
        "machines": {"Query"},
        "audit_log": {"PutItem"},
    },
    "get_machine_status": {
        "technicians": {"GetItem"},
        "machines": {"GetItem"},
        "audit_log": {"PutItem"},
    },
    "request_restart": {
        "technicians": {"GetItem"},
        "tickets": {"GetItem"},
        "machines": {"GetItem"},
        "pending_actions": {"PutItem"},
        "audit_log": {"PutItem"},
    },
    "add_ticket_note": {
        "technicians": {"GetItem"},
        "tickets": {"UpdateItem"},
        "audit_log": {"PutItem"},
    },
    "approve": {
        "technicians": {"GetItem"},
        "machines": {"GetItem", "UpdateItem"},
        "pending_actions": {"GetItem", "UpdateItem"},
        "audit_log": {"PutItem"},
    },
    "decline": {"pending_actions": {"GetItem", "UpdateItem"}, "audit_log": {"PutItem"}},
}


def test_function_roles_match_access_table(
    functions_template: assertions.Template, data_stack: Stack
) -> None:
    ids = {
        key: _logical_id(data_stack, key)
        for key in ("technicians", "machines", "tickets", "pending_actions", "audit_log")
    }
    roles = role_statements(functions_template)
    for function, expected in EXPECTED_ACCESS.items():
        granted: dict[str, set[str]] = {}
        for st in roles[role_name(function)]:
            dynamo = [a for a in actions(st) if a.startswith("dynamodb:")]
            if st["Effect"] != "Allow" or not dynamo:
                continue
            for res in resource_list(st):
                text = json.dumps(res)
                keys = [key for key, logical in ids.items() if logical in text]
                assert len(keys) == 1, f"{function}: unrecognised resource {text}"
                granted.setdefault(keys[0], set()).update(a.split(":", 1)[1] for a in dynamo)
        assert granted == expected, function


def test_request_restart_denies_machine_writes(
    functions_template: assertions.Template, data_stack: Stack
) -> None:
    machines = _logical_id(data_stack, "machines")
    denies = [
        st
        for st in role_statements(functions_template)[role_name("request_restart")]
        if st["Effect"] == "Deny"
    ]
    assert len(denies) == 1
    assert set(actions(denies[0])) == WRITES
    assert machines in json.dumps(denies[0])

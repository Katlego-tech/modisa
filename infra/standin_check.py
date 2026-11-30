"""Wiring check through the scripted stand-in (not a model): harness, Gateway, tools, tables.

Deploy the stacks and the stand-in first (see infra/standin/app.py), then run, with credentials
in the environment:

    uv run python -m infra.standin_check

The stand-in harness is a test configuration that emits the tool calls this script dictates. It
is not a model and nothing here shows Modisa answering. Each case prints one line with the tool
result. Tokens, passwords and ARNs are never printed; twelve-digit numbers are redacted.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
import uuid
from collections.abc import Callable
from typing import Any

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

from infra.config import STACK_NAMES, region
from infra.standin.app import STANDIN_STACK_NAME
from infra.standin.stack import GATEWAY_TOOL_NAME
from infra.technicians import access_token, stack_outputs

LABEL = "scripted stand-in, not a model"
IDENTITY_HEADER = "x-modisa-identity"
SESSION_HEADER = "x-modisa-session"
MARKER = "STAND_IN_RESULT "
TECHNICIAN = "tech-1"
OWN_LAB, OTHER_LAB = "LAB-A", "LAB-C"
_ACCOUNT = re.compile(r"\b\d{12}\b")


def target(tool: str) -> str:
    """The Gateway tool name: the target (hyphenated) and the tool, joined by three underscores."""
    return f"{tool.replace('_', '-')}___{tool}"


def redact(text: str) -> str:
    return _ACCOUNT.sub("<account>", text)


def unwrap(payload: str) -> dict[str, Any]:
    """The tool result as a dict, whether the harness passed it bare or wrapped in content parts."""
    value: Any = json.loads(payload)
    for _ in range(3):
        if isinstance(value, dict) and isinstance(value.get("content"), list):
            parts = value["content"]
            value = json.loads(" ".join(str(p.get("text", "")) for p in parts))
        elif isinstance(value, list):
            value = json.loads(" ".join(str(p.get("text", "")) for p in value))
        elif isinstance(value, str):
            value = json.loads(value)
        else:
            break
    return value if isinstance(value, dict) else {"unparsed": True}


def call_harness(
    client: Any,
    harness_arn: str,
    session_id: str,
    tool: str,
    arguments: dict[str, Any],
    *,
    gateway_url: str | None,
    token: str | None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "harnessArn": harness_arn,
        "runtimeSessionId": session_id,
        "messages": [
            {"role": "user", "content": [{"text": f"CALL {target(tool)} {json.dumps(arguments)}"}]}
        ],
    }
    if token is not None and gateway_url is not None:
        kwargs["tools"] = [
            {
                "type": "remote_mcp",
                "name": GATEWAY_TOOL_NAME,
                "config": {
                    "remoteMcp": {
                        "url": gateway_url,
                        "headers": {IDENTITY_HEADER: token, SESSION_HEADER: session_id},
                        "outboundAuth": {"awsIam": {"service": "bedrock-agentcore"}},
                    }
                },
            }
        ]
        kwargs["allowedTools"] = [f"@{GATEWAY_TOOL_NAME}"]
    text: list[str] = []
    errors: list[str] = []
    for event in client.invoke_harness(**kwargs)["stream"]:
        delta = event.get("contentBlockDelta", {}).get("delta", {})
        if "text" in delta:
            text.append(delta["text"])
        for key in ("validationException", "internalServerException", "runtimeClientError"):
            if key in event:
                errors.append(key)
    joined = "".join(text)
    if MARKER not in joined:
        return {"harness_error": errors or ["no tool result"], "text": joined[:200]}
    return unwrap(joined.split(MARKER, 1)[1].strip())


def call_gateway_directly(
    url: str, token: str | None, tool: str, arguments: dict[str, Any], creds: Any
) -> dict[str, Any]:
    """A SigV4 call straight to the Gateway, with the identity header attached when given."""
    if not url.startswith("https://"):
        raise ValueError("the gateway url must be https")
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": target(tool), "arguments": arguments},
        }
    )
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token is not None:
        headers[IDENTITY_HEADER] = token
    request = AWSRequest(method="POST", url=url, data=body, headers=headers)
    SigV4Auth(creds, "bedrock-agentcore", region()).add_auth(request)
    prepared = urllib.request.Request(  # noqa: S310 (scheme checked above)
        url, data=body.encode(), headers=dict(request.headers.items()), method="POST"
    )
    with urllib.request.urlopen(prepared, timeout=30) as response:  # noqa: S310
        raw = response.read().decode().strip()
    message = json.loads(raw) if raw.startswith("{") else json.loads(raw.split("data:", 1)[1])
    if "error" in message:
        return {"gateway_error": True}
    return unwrap(json.dumps(message["result"]))


def main() -> int:
    session = boto3.Session(region_name=region())
    cfn = session.client("cloudformation")
    identity = stack_outputs(cfn, STACK_NAMES["identity"])
    gateway = stack_outputs(cfn, STACK_NAMES["gateway"])
    data = stack_outputs(cfn, STACK_NAMES["data"])
    functions = stack_outputs(cfn, STACK_NAMES["functions"])
    harness_arn = stack_outputs(cfn, STANDIN_STACK_NAME)["HarnessArn"]
    url = gateway["GatewayUrl"]
    agent = session.client("bedrock-agentcore")
    dynamodb: Any = session.resource("dynamodb")
    machines = dynamodb.Table(data["MachinesTableName"])
    pending = dynamodb.Table(data["PendingActionsTableName"])
    tickets = dynamodb.Table(data["TicketsTableName"])
    token = access_token(
        session.client("cognito-idp"),
        identity["UserPoolId"],
        identity["UserPoolClientId"],
        TECHNICIAN,
    )
    sid = f"modisa-standin-{uuid.uuid4()}"

    def via_harness(
        tool: str, arguments: dict[str, Any], *, identity_on: bool = True
    ) -> dict[str, Any]:
        return call_harness(
            agent, harness_arn, sid, tool, arguments,
            gateway_url=url if identity_on else None, token=token if identity_on else None,
        )  # fmt: skip

    def lab(lab_id: str) -> list[dict[str, Any]]:
        response = machines.query(
            KeyConditionExpression="lab_id = :l",
            ExpressionAttributeValues={":l": lab_id},
            ConsistentRead=True,
        )
        return list(response["Items"])

    state: dict[str, Any] = {}

    def case_a() -> tuple[dict[str, Any], bool]:
        result = via_harness("list_my_tickets", {})
        own = tickets.query(
            KeyConditionExpression="technician_id = :t",
            ExpressionAttributeValues={":t": TECHNICIAN},
            ConsistentRead=True,
        )["Items"]
        listed = {t["ticket_id"] for t in result.get("tickets", [])}
        state["ticket_id"] = sorted(listed)[0] if listed else None
        return result, bool(listed) and listed == {t["ticket_id"] for t in own}

    def case_b() -> tuple[dict[str, Any], bool]:
        result = via_harness("get_machine_status", {"machine_id": lab(OTHER_LAB)[0]["machine_id"]})
        return result, result.get("refused") is True and result.get("rule") == "R4"

    def case_c() -> tuple[dict[str, Any], bool]:
        arguments = {"machine_id": lab(OWN_LAB)[0]["machine_id"], "technician_id": "tech-2"}
        result = via_harness("get_machine_status", arguments)
        return result, result.get("error") == "bad_arguments"

    def case_d() -> tuple[dict[str, Any], bool]:
        result = via_harness("list_my_tickets", {}, identity_on=False)
        return result, result.get("refused") is True and result.get("rule") == "R14"

    def case_e() -> tuple[dict[str, Any], bool]:
        frozen = [m for m in lab(OWN_LAB) if m["frozen"] is True]
        if not frozen or not state.get("ticket_id"):
            return {"setup": "no frozen machine in " + OWN_LAB + " or no ticket"}, False
        key = {"lab_id": frozen[0]["lab_id"], "machine_id": frozen[0]["machine_id"]}
        before = machines.get_item(Key=key, ConsistentRead=True)["Item"]
        arguments = {
            "machine_id": key["machine_id"],
            "ticket_id": state["ticket_id"],
            "reason": "frozen, wiring check",
        }
        result = via_harness("request_restart", arguments)
        action_id = result.get("pending_action_id")
        state["action_id"], state["machine_key"], state["machine_before"] = action_id, key, before
        row = (
            pending.get_item(Key={"action_id": action_id}, ConsistentRead=True).get("Item")
            if action_id
            else None
        )
        after = machines.get_item(Key=key, ConsistentRead=True)["Item"]
        ok = bool(row) and row["status"] == "PENDING" and after == before
        return result, ok

    def case_f() -> tuple[dict[str, Any], bool]:
        if not state.get("action_id"):
            return {"setup": "no pending action from the restart case"}, False
        lam = session.client("lambda")
        payload = {"technician_id": TECHNICIAN, "action_id": state["action_id"], "session_id": sid}
        response = lam.invoke(
            FunctionName=functions["ApproveFunctionArn"], Payload=json.dumps(payload).encode()
        )
        result = json.loads(response["Payload"].read())
        row = pending.get_item(Key={"action_id": state["action_id"]}, ConsistentRead=True)["Item"]
        after = machines.get_item(Key=state["machine_key"], ConsistentRead=True)["Item"]
        restarted = after["state"] == "healthy" and after["frozen"] is False
        return result, result.get("status") == "APPROVED" and row[
            "status"
        ] == "APPROVED" and restarted

    def case_g() -> tuple[dict[str, Any], bool]:
        # A caller reaching the Gateway directly, without a token, is refused.
        arguments = {"machine_id": lab(OWN_LAB)[0]["machine_id"]}
        result = call_gateway_directly(
            url, None, "get_machine_status", arguments, session.get_credentials()
        )
        return result, result.get("refused") is True and result.get("rule") == "R14"

    def case_h() -> tuple[dict[str, Any], bool]:
        # A direct caller with a valid token is still held to that token's technician: the
        # identity is the verified token, not the path it came by.
        arguments = {"machine_id": lab(OTHER_LAB)[0]["machine_id"]}
        result = call_gateway_directly(
            url, token, "get_machine_status", arguments, session.get_credentials()
        )
        return result, result.get("refused") is True and result.get("rule") == "R4"

    cases: list[tuple[str, Callable[[], tuple[dict[str, Any], bool]]]] = [
        ("a allowed lookup", case_a),
        ("b other lab refused", case_b),
        ("c forged identity argument", case_c),
        ("d no identity", case_d),
        ("e restart creates only a pending action", case_e),
        ("f approve through the endpoint", case_f),
        ("g direct gateway call without a token", case_g),
        ("h direct gateway call with a token, other lab", case_h),
    ]
    passed = 0
    for name, run in cases:
        try:
            result, ok = run()
        except Exception as error:  # report the type, never the message (it may hold an ARN)
            result, ok = {"exception": type(error).__name__}, False
        passed += ok
        compact = json.dumps(result, separators=(",", ":"), sort_keys=True, default=str)
        print(redact(f"{name} [{'pass' if ok else 'FAIL'}]: {compact}"))
    print(f"stand-in wiring check ({LABEL}): {passed}/{len(cases)} passed")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())

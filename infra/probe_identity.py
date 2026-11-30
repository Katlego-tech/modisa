"""Identity probe: what does a Gateway Lambda target see of the caller, directly and via a harness?

Run after deploying the probe stack (see infra/probe/stack.py):

    uv run python -m infra.probe_identity

It calls the probe tool `whoami` as two different users (dummy identity values, never real tokens)
and once with no identity, first straight to the Gateway and then through the probe harness. Every
call sends a forged `technician_id` argument as well, to show what a target must not trust. Output
is one line per case with what the Lambda target reported. No account id is printed.
"""

from __future__ import annotations

import json
import sys
import urllib.request
import uuid
from typing import Any

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

from infra.config import region
from infra.probe.app import PROBE_STACK_NAME
from infra.probe.stack import HARNESS_GATEWAY_TOOL, TARGET_NAME

IDENTITY_HEADER = "x-modisa-identity"
USERS = {"A": "probe-technician-a", "B": "probe-technician-b"}
TOOL = f"{TARGET_NAME}___whoami"


def stack_outputs(cloudformation: Any) -> dict[str, str]:
    stack = cloudformation.describe_stacks(StackName=PROBE_STACK_NAME)["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in stack.get("Outputs", [])}


def _mcp_result(raw: str) -> dict[str, Any]:
    """The JSON-RPC message from a plain JSON or a server-sent-events body."""
    raw = raw.strip()
    if raw.startswith("{"):
        return json.loads(raw)
    for line in raw.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:].strip())
    raise ValueError("no JSON-RPC message in the response")


def _seen(tool_text: str) -> dict[str, Any]:
    echo = json.loads(tool_text)
    headers = echo.get("propagated_headers") or {}
    return {
        "identity_header": headers.get(IDENTITY_HEADER),
        "technician_id_argument": (echo.get("arguments") or {}).get("technician_id"),
        "headers_reaching_gateway": headers.get("x-probe-headers"),
        "client_context_keys": echo.get("client_context_keys"),
    }


def call_gateway_directly(url: str, identity: str | None, credentials: Any) -> dict[str, Any]:
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": TOOL,
                "arguments": {"note": "direct call", "technician_id": "forged-in-arguments"},
            },
        }
    )
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if identity is not None:
        headers[IDENTITY_HEADER] = identity
    request = AWSRequest(method="POST", url=url, data=body, headers=headers)
    SigV4Auth(credentials, "bedrock-agentcore", region()).add_auth(request)
    if not url.startswith("https://"):
        raise ValueError("the gateway url must be https")
    prepared = urllib.request.Request(  # noqa: S310 (scheme checked above)
        url, data=body.encode(), headers=dict(request.headers.items()), method="POST"
    )
    with urllib.request.urlopen(prepared, timeout=30) as response:  # noqa: S310
        message = _mcp_result(response.read().decode())
    if "error" in message:
        return {"error": message["error"]}
    result = message["result"]
    if result.get("isError"):
        return {"tool_error": result.get("content")}
    return _seen(result["content"][0]["text"])


def call_through_harness(
    client: Any, harness_arn: str, gateway_url: str, identity: str | None, **extra: Any
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "harnessArn": harness_arn,
        "runtimeSessionId": f"modisa-probe-{uuid.uuid4()}",
        "messages": [{"role": "user", "content": [{"text": "Run the identity probe."}]}],
        **extra,
    }
    if identity is not None:
        # The caller (the trusted invoke function in production) attaches the Gateway for this one
        # invocation as a remote MCP server with a fixed header. The model never sees the header.
        kwargs["tools"] = [
            {
                "type": "remote_mcp",
                "name": HARNESS_GATEWAY_TOOL,
                "config": {
                    "remoteMcp": {
                        "url": gateway_url,
                        "headers": {IDENTITY_HEADER: identity},
                        "outboundAuth": {"awsIam": {"service": "bedrock-agentcore"}},
                    }
                },
            }
        ]
        kwargs["allowedTools"] = [f"@{HARNESS_GATEWAY_TOOL}"]
    text, tool_results, errors, stop = [], [], [], None
    for event in client.invoke_harness(**kwargs)["stream"]:
        if "contentBlockDelta" in event:
            delta = event["contentBlockDelta"].get("delta", {})
            if "text" in delta:
                text.append(delta["text"])
            if "toolResult" in delta:
                tool_results.append(delta["toolResult"])
        elif "messageStop" in event:
            stop = event["messageStop"].get("stopReason")
        else:
            for key in ("validationException", "internalServerException", "runtimeClientError"):
                if key in event:
                    errors.append({key: event[key]})
    joined = "".join(text)
    marker = "PROBE_RESULT "
    if marker in joined:
        payload = joined.split(marker, 1)[1].strip()
        try:
            return _seen(payload)
        except ValueError:
            return {"stop": stop, "unparsed_result": payload[:500]}
    return {"stop": stop, "text": joined[:500], "tool_results": tool_results[:2], "errors": errors}


def main() -> int:
    session = boto3.Session(region_name=region())
    outputs = stack_outputs(session.client("cloudformation"))
    credentials = session.get_credentials()
    gateway_url, harness_arn = outputs["GatewayUrl"], outputs["HarnessArn"]
    agent = session.client("bedrock-agentcore")

    cases: list[tuple[str, dict[str, Any]]] = []
    for user, identity in USERS.items():
        seen = call_gateway_directly(gateway_url, identity, credentials)
        cases.append((f"direct, user {user}", seen))
    cases.append(("direct, no identity", call_gateway_directly(gateway_url, None, credentials)))
    for user, identity in USERS.items():
        seen = call_through_harness(agent, harness_arn, gateway_url, identity)
        cases.append((f"harness, user {user}", seen))
    cases.append(
        (
            "harness, default gateway tool, actorId and runtimeUserId set",
            call_through_harness(
                agent,
                harness_arn,
                gateway_url,
                None,
                actorId="probe-actor-a",
                runtimeUserId="probe-user-a",
            ),
        )
    )
    for name, seen in cases:
        print(f"{name}: {json.dumps(seen, sort_keys=True)}")

    by_name = dict(cases)
    distinct = {by_name[f"harness, user {u}"].get("identity_header") for u in USERS} == set(
        USERS.values()
    )
    print(f"two different identities seen through the harness: {distinct}")
    return 0 if distinct else 1


if __name__ == "__main__":
    sys.exit(main())

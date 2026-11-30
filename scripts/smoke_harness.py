"""Smoke test of the real harness `modisa` with its real model.

    uv run python scripts/smoke_harness.py

Credentials come from the environment. It signs in as the first technician, attaches the Gateway
for this one invocation with the identity and session headers, and asks which tickets are
assigned. It passes only if the stream ends with end_turn, the text is non-empty and the model
used the list_my_tickets tool. On any error it prints the error type and message (twelve-digit
numbers redacted) and exits 1. Tokens, passwords and ARNs are never printed.
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import boto3

from infra.config import STACK_NAMES, region
from infra.technicians import access_token, stack_outputs

QUESTION = "Which tickets are assigned to me?"
TOOL_NAME = "list_my_tickets"
ERROR_KEYS = (
    "validationException",
    "internalServerException",
    "runtimeClientError",
    "throttlingException",
    "serviceUnavailableException",
)


def redact(text: str) -> str:
    return re.sub(r"\b\d{12}\b", "<account>", text)


def tool_uses(value: Any) -> list[str]:
    """Every tool name in the toolUse blocks of one stream event."""
    found: list[str] = []
    if isinstance(value, dict):
        use = value.get("toolUse")
        if isinstance(use, dict) and isinstance(use.get("name"), str):
            found.append(use["name"])
        for item in value.values():
            found.extend(tool_uses(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(tool_uses(item))
    return found


def run() -> int:
    session = boto3.Session(region_name=region())
    cfn = session.client("cloudformation")
    identity = stack_outputs(cfn, STACK_NAMES["identity"])
    gateway = stack_outputs(cfn, STACK_NAMES["gateway"])
    harness = stack_outputs(cfn, STACK_NAMES["harness"])
    token = access_token(
        session.client("cognito-idp"),
        identity["UserPoolId"],
        identity["UserPoolClientId"],
        "tech-1",
    )
    session_id = f"modisa-smoke-{uuid.uuid4()}"
    response = session.client("bedrock-agentcore").invoke_harness(
        harnessArn=harness["HarnessArn"],
        runtimeSessionId=session_id,
        messages=[{"role": "user", "content": [{"text": QUESTION}]}],
        tools=[
            {
                "type": "remote_mcp",
                "name": "modisa-gateway",
                "config": {
                    "remoteMcp": {
                        "url": gateway["GatewayUrl"],
                        "headers": {"x-modisa-identity": token, "x-modisa-session": session_id},
                        "outboundAuth": {"awsIam": {"service": "bedrock-agentcore"}},
                    }
                },
            }
        ],
        allowedTools=["@modisa-gateway", "@confirm_with_technician"],
    )
    text: list[str] = []
    used: list[str] = []
    stop: str | None = None
    for event in response["stream"]:
        for key in ERROR_KEYS:
            if key in event:
                message = event[key].get("message", "") if isinstance(event[key], dict) else ""
                print(redact(f"stream error {key}: {message}"))
                return 1
        delta = event.get("contentBlockDelta", {}).get("delta", {})
        if "text" in delta:
            text.append(delta["text"])
        used.extend(tool_uses(event))
        if "messageStop" in event:
            stop = event["messageStop"].get("stopReason")
    answered = bool("".join(text).strip())
    called = any(name.endswith(TOOL_NAME) for name in used)
    checks = {"end_turn": stop == "end_turn", "text": answered, "list_my_tickets": called}
    print(json.dumps({"stopReason": stop, "tools_used": sorted(set(used)), "checks": checks}))
    return 0 if all(checks.values()) else 1


def main() -> int:
    try:
        return run()
    except Exception as error:
        print(redact(f"{type(error).__name__}: {error}"))
        return 1


if __name__ == "__main__":
    sys.exit(main())

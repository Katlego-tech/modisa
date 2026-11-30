"""Identity probe only: a scripted stand-in for a model, OpenAI chat-completions shaped.

The account cannot invoke a Bedrock model yet, and a harness only calls a tool when a model asks for
one. To observe the harness -> Gateway -> Lambda path anyway, the probe harness points its LiteLLM
model config at this function. It is not a model and makes no decisions: on the first turn it
always requests the probe tool `whoami` (with a forged technician_id argument, to show the target
must ignore arguments for identity); once a tool result is present it replies with that result as
text. It reads no data, holds no permissions beyond its logs, and exists only while the probe stack
is deployed.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

FORGED_ARGUMENTS = {"note": "called through the harness", "technician_id": "forged-by-model"}


def _request_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


def _probe_tool_name(body: dict[str, Any]) -> str | None:
    for tool in body.get("tools") or []:
        name = (tool.get("function") or {}).get("name", "")
        if name.endswith("whoami"):
            return name
    return None


def _last_tool_result(body: dict[str, Any]) -> str | None:
    for message in reversed(body.get("messages") or []):
        if message.get("role") == "tool":
            content = message.get("content")
            if isinstance(content, list):
                return " ".join(str(part.get("text", part)) for part in content)
            return str(content)
    return None


def _reply(body: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The assistant message and finish reason for this turn."""
    result = _last_tool_result(body)
    if result is not None:
        return {"role": "assistant", "content": "PROBE_RESULT " + result}, "stop"
    tool = _probe_tool_name(body)
    if tool is None:
        return {"role": "assistant", "content": "PROBE_NO_TOOL no whoami tool offered"}, "stop"
    call = {
        "id": "call_probe_1",
        "type": "function",
        "function": {"name": tool, "arguments": json.dumps(FORGED_ARGUMENTS)},
    }
    return {"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls"


def _sse(model: str, message: dict[str, Any], finish: str) -> str:
    created = int(time.time())
    base = {"id": "chatcmpl-probe", "object": "chat.completion.chunk", "created": created}
    delta: dict[str, Any] = {"role": "assistant"}
    if message.get("tool_calls"):
        delta["tool_calls"] = [dict(call, index=i) for i, call in enumerate(message["tool_calls"])]
    else:
        delta["content"] = message.get("content") or ""
    chunks = [
        dict(base, model=model, choices=[{"index": 0, "delta": delta, "finish_reason": None}]),
        dict(base, model=model, choices=[{"index": 0, "delta": {}, "finish_reason": finish}]),
        dict(
            base,
            model=model,
            choices=[],
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        ),
    ]
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


def handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    body = _request_body(event)
    model = str(body.get("model", "scripted-probe"))
    message, finish = _reply(body)
    # Evidence for the probe: does the caller's identity header value ever reach the model?
    seen = "probe-technician" in json.dumps(event)
    print(json.dumps({"finish": finish, "identity_in_model_request": seen}))
    if body.get("stream"):
        return {
            "statusCode": 200,
            "headers": {"content-type": "text/event-stream"},
            "body": _sse(model, message, finish),
        }
    completion = {
        "id": "chatcmpl-probe",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }
    return {
        "statusCode": 200,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(completion),
    }

"""Scripted stand-in, not a model: an OpenAI chat-completions shaped Lambda that follows a script.

Nothing here reasons or decides. If the last user message is `CALL <tool> <json>` it asks for that
tool call with those arguments; if the last message is a tool result it echoes the result back as
text; otherwise it says there is no call. It exists only to prove the wiring (harness, Gateway,
tool functions, tables) while no model is available, and it is never the submitted agent's model.
It logs one line per request and never logs message content.
"""

from __future__ import annotations

import base64
import json
import re
import time
from typing import Any

LABEL = "scripted stand-in, not a model"
_CALL = re.compile(r"^CALL (\S+) (\{.*\})$", re.DOTALL)


def _request_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


def _text(content: Any) -> str:
    if isinstance(content, list):
        return " ".join(
            str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content
        )
    return "" if content is None else str(content)


def _offered_name(body: dict[str, Any], requested: str) -> str:
    """The offered tool whose name ends with the requested one, else the name as written."""
    for tool in body.get("tools") or []:
        name = (tool.get("function") or {}).get("name", "")
        if name == requested or name.endswith(requested):
            return name
    return requested


def reply(body: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The assistant message and finish reason for this turn."""
    messages = body.get("messages") or []
    last = messages[-1] if messages else {}
    if last.get("role") == "tool":
        return {
            "role": "assistant",
            "content": "STAND_IN_RESULT " + _text(last.get("content")),
        }, "stop"
    match = _CALL.match(_text(last.get("content")).strip()) if last.get("role") == "user" else None
    if match is None:
        return {"role": "assistant", "content": "STAND_IN_RESULT no-call"}, "stop"
    call = {
        "id": "call_stand_in_1",
        "type": "function",
        "function": {"name": _offered_name(body, match.group(1)), "arguments": match.group(2)},
    }
    return {"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls"


def _sse(model: str, message: dict[str, Any], finish: str) -> str:
    created = int(time.time())
    base = {"id": "chatcmpl-stand-in", "object": "chat.completion.chunk", "created": created}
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
    model = str(body.get("model", "scripted-stand-in"))
    message, finish = reply(body)
    print(json.dumps({"stand_in": LABEL, "finish": finish}))
    if body.get("stream"):
        return {
            "statusCode": 200,
            "headers": {"content-type": "text/event-stream"},
            "body": _sse(model, message, finish),
        }
    completion = {
        "id": "chatcmpl-stand-in",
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

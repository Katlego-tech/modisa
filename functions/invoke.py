"""The browser-facing API: one function behind a Function URL, every request authenticated here.

Routes live under /api. The caller is the technician in a verified Cognito access token; nothing
in a body or a path can change that. The agent runs in an AgentCore harness and its answer is
streamed back as server-sent events. Nothing here logs a token, a header or a body.
"""

from __future__ import annotations

import base64
import functools
import json
import os
import re
import time
import uuid
from collections.abc import Generator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

from agent import audit
from agent.approval import cancel_action
from agent.store import TableNames, dynamodb_resource
from agent.tools import lookups
from functions.decision import validate_decision
from functions.identity import IdentityError, VerifiedIdentity, verify_access_token

MAX_BODY_BYTES = 8192
MAX_MESSAGE_CHARS = 2000
RATE_LIMIT_PER_MINUTE = 10
SESSION_TTL_S = 24 * 3600
CONFIRM_TOOL = json.loads((Path(__file__).with_name("confirm_tool.json")).read_text())
GATEWAY_TOOL = "modisa-gateway"
CONFIRM_NAME = CONFIRM_TOOL["name"]

_SESSION_ID = re.compile(r"^sess-[0-9a-f]{32}$")
_ACTION_ID = re.compile(r"^act-[a-z0-9]{6,32}$")
_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_ROUTE_ACTION = re.compile(r"^/api/actions/([^/]+)/(approve|decline)$")

RULE_BY_TOPIC = {"credentials and secrets": "R5", "network and firewall changes": "R6"}
UNAVAILABLE_HINTS = (
    "ConverseStream",
    "not available for this account",
    "use case details",
    "Too many tokens per day",
)


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes | None = None
    stream: Iterator[bytes] | None = None

    def chunks(self) -> Iterator[bytes]:
        if self.stream is not None:
            yield from self.stream
        elif self.body is not None:
            yield self.body


def json_response(status: int, payload: Any) -> Response:
    body = json.dumps(payload, separators=(",", ":"), default=str).encode()
    return Response(status, {"content-type": "application/json"}, body=body)


def sse(event_type: str, data: Any) -> bytes:
    return f"event: {event_type}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


# AWS clients and environment, behind getters so tests can replace them.


@functools.cache
def _agentcore_client() -> Any:
    return boto3.client("bedrock-agentcore")


@functools.cache
def _bedrock_runtime_client() -> Any:
    return boto3.client("bedrock-runtime")


@functools.cache
def _lambda_client() -> Any:
    return boto3.client("lambda")


def _env(name: str) -> str:
    return os.environ[name]


def _checks_output() -> bool:
    """True unless the harness model is Bedrock, whose calls carry the guardrail themselves.

    An unset or unknown provider checks output, so a missing variable fails closed.
    """
    return os.environ.get("MODEL_PROVIDER") != "bedrock"


def _table(name: str) -> Any:
    return dynamodb_resource().Table(name)


def _sessions() -> Any:
    return _table(_env("SESSIONS_TABLE"))


def call_endpoint(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Invoke the deployed approve or decline function and return its JSON result."""
    function = _env("APPROVE_FUNCTION" if name == "approve" else "DECLINE_FUNCTION")
    response = _lambda_client().invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    result = json.loads(response["Payload"].read())
    return result if isinstance(result, dict) else {"error": "bad_response"}


# Authentication


@dataclass(frozen=True)
class Caller:
    identity: VerifiedIdentity
    token: str
    row: dict[str, Any]

    @property
    def technician(self) -> str:
        return self.identity.technician_id

    @property
    def audit_session(self) -> str:
        return "web-" + self.technician


def authenticate(headers: dict[str, str]) -> Caller | None:
    value = headers.get("authorization", "").strip()
    if value[:7].lower() != "bearer ":
        return None
    token = value[7:].strip()
    if not token:
        return None
    try:
        identity = verify_access_token(token)
    except IdentityError:
        return None
    item = (
        _table(TableNames.from_env().technicians)
        .get_item(Key={"technician_id": identity.technician_id}, ConsistentRead=True)
        .get("Item")
    )
    if not item:
        return None
    return Caller(identity, token, lookups.plain(item))


# Request parsing


class BadRequest(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def _decode_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body") or ""
    data = base64.b64decode(raw) if event.get("isBase64Encoded") else raw.encode()
    if len(data) > MAX_BODY_BYTES:
        raise BadRequest("too_large", 413)
    if not data.strip():
        return {}
    try:
        value = json.loads(data)
    except ValueError as error:
        raise BadRequest("body is not valid JSON") from error
    if not isinstance(value, dict):
        raise BadRequest("body must be a JSON object")
    return value


def _optional_text(body: dict[str, Any], key: str, pattern: re.Pattern[str]) -> str | None:
    value = body.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise BadRequest(f"{key} is not valid")
    return value


def _check_message(body: dict[str, Any]) -> str:
    message = body.get("message")
    if not isinstance(message, str) or not message.strip():
        raise BadRequest("message must be a non-empty string")
    if len(message) > MAX_MESSAGE_CHARS:
        raise BadRequest("too_large", 413)
    return message


# Sessions and rate limit


def _own_session(caller: Caller, session_id: str) -> dict[str, Any] | None:
    item = (
        _sessions()
        .get_item(
            Key={"technician_id": caller.technician, "session_id": session_id}, ConsistentRead=True
        )
        .get("Item")
    )
    return lookups.plain(item) if item else None


def _new_session(caller: Caller) -> str:
    session_id = "sess-" + uuid.uuid4().hex
    _sessions().put_item(
        Item={
            "technician_id": caller.technician,
            "session_id": session_id,
            "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "ttl": int(time.time()) + SESSION_TTL_S,
        }
    )
    return session_id


def _take_rate_slot(caller: Caller) -> int | None:
    """None when the call may go ahead, else the seconds until the next minute."""
    now = int(time.time())
    minute = now // 60
    try:
        _sessions().update_item(
            Key={"technician_id": caller.technician, "session_id": f"rate#{minute}"},
            UpdateExpression="ADD n :one SET #ttl = :ttl",
            ConditionExpression="attribute_not_exists(n) OR n < :max",
            ExpressionAttributeNames={"#ttl": "ttl"},
            ExpressionAttributeValues={
                ":one": 1,
                ":max": RATE_LIMIT_PER_MINUTE,
                ":ttl": now + 120,
            },
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return max(1, (minute + 1) * 60 - now)
    return None


# Guardrail mapping


def map_guardrail(response: dict[str, Any]) -> str | None:
    """The rule id for what an ApplyGuardrail response matched, or None when nothing mapped."""
    rules: list[str] = []
    for assessment in response.get("assessments") or []:
        for topic in (assessment.get("topicPolicy") or {}).get("topics") or []:
            if topic.get("name") in RULE_BY_TOPIC:
                rules.append(RULE_BY_TOPIC[topic["name"]])
        for flt in (assessment.get("contentPolicy") or {}).get("filters") or []:
            if flt.get("type") == "PROMPT_ATTACK":
                rules.append("R7")
        sensitive = assessment.get("sensitiveInformationPolicy") or {}
        if sensitive.get("piiEntities") or sensitive.get("regexes"):
            rules.append("R5")
    for rule in ("R5", "R6", "R7"):
        if rule in rules:
            return rule
    return None


def _apply_guardrail(source: str, text: str) -> tuple[bool, str | None]:
    response = _bedrock_runtime_client().apply_guardrail(
        guardrailIdentifier=_env("GUARDRAIL_ID"),
        guardrailVersion=_env("GUARDRAIL_VERSION"),
        source=source,
        content=[{"text": {"text": text}}],
    )
    if response.get("action") != "GUARDRAIL_INTERVENED":
        return False, None
    return True, map_guardrail(response)


def _refusal_event(rule: str | None, source: str, message: str | None = None) -> bytes:
    text = message or (
        f"Modisa can't help with that ({rule})." if rule else "Modisa can't help with that."
    )
    return sse("refusal", {"refused": True, "rule": rule, "message": text, "source": source})


# Error classification


def classify_error(text: str) -> tuple[str, str]:
    if any(hint in text for hint in UNAVAILABLE_HINTS):
        return "model_unavailable", "The agent's model is not available yet."
    return "stream_failed", "The agent did not answer. Try again."


def _error_text(error: BaseException) -> str:
    if isinstance(error, ClientError):
        return str(error.response.get("Error", {}).get("Message", ""))
    return str(error)


def _log_failure(error: BaseException) -> None:
    code = ""
    if isinstance(error, ClientError):
        code = str(error.response.get("Error", {}).get("Code", ""))
    print(json.dumps({"stream_failure": type(error).__name__, "code": code}))


# Stream mapping


def _bare(name: str) -> str:
    return name.split("___")[-1]


def _json_parts(parts: list[Any]) -> Any:
    """The tool result as a value, from text or json parts, unwrapping Gateway content lists."""
    texts: list[str] = []
    for part in parts:
        if isinstance(part, dict) and "json" in part:
            value = part["json"]
            return _unwrap(value)
        if isinstance(part, dict) and "text" in part:
            texts.append(str(part["text"]))
    return _unwrap("".join(texts))


def _unwrap(value: Any) -> Any:
    for _ in range(4):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return value
        elif isinstance(value, dict) and isinstance(value.get("content"), list):
            parts = value["content"]
            if parts and all(isinstance(p, dict) for p in parts):
                value = _json_parts(parts)
            else:
                return value
        elif isinstance(value, list) and value and all(isinstance(p, dict) for p in value):
            if any("text" in p or "json" in p for p in value):
                value = _json_parts(value)
            else:
                return value
        else:
            return value
    return value


def _pending_status(action_id: str) -> str | None:
    item = (
        _table(TableNames.from_env().pending_actions)
        .get_item(Key={"action_id": action_id}, ConsistentRead=True)
        .get("Item")
    )
    return str(item["status"]) if item and "status" in item else None


@dataclass
class _Block:
    kind: str
    tool_use_id: str = ""
    name: str = ""
    text: str = ""
    parts: list[Any] = field(default_factory=list)


class StreamMapper:
    """Turns harness stream events into the browser's server-sent events.

    With `check_output`, the assistant's text is held back and checked with ApplyGuardrail (OUTPUT)
    when the turn ends or pauses for approval; nothing the model wrote reaches the browser before
    that check passes. Tool events are not held: they carry tool results, not model text.
    """

    def __init__(
        self, session_id: str, caller: Caller, *, route: str = "chat", check_output: bool = False
    ) -> None:
        self.session_id = session_id
        self.caller = caller
        self.route = route
        self.checking = check_output
        self.text_seen = ""
        self.queued: list[bytes] = []
        self.proposed: list[str] = []
        self.blocks: dict[int, _Block] = {}
        self.names: dict[str, str] = {}
        self.inputs: dict[str, dict[str, Any]] = {}
        self.emitted = ""
        self.held = ""
        self.confirm: dict[str, Any] | None = None
        self.finished = False

    def _token(self, text: str) -> Iterator[bytes]:
        if not text:
            return
        self.emitted += text
        if self.checking:
            self.queued.append(sse("token", {"text": text}))
            return
        yield sse("token", {"text": text})

    def _flush(self) -> Iterator[bytes]:
        held, self.held = self.held, ""
        yield from self._token(held)

    def feed(self, event: dict[str, Any]) -> Iterator[bytes]:
        for key in ("runtimeClientError", "internalServerException", "validationException"):
            if key in event:
                message = event[key].get("message", "") if isinstance(event[key], dict) else ""
                yield from self._fail(message)
                return
        if "contentBlockStart" in event:
            yield from self._start(event["contentBlockStart"])
        elif "contentBlockDelta" in event:
            yield from self._delta(event["contentBlockDelta"])
        elif "contentBlockStop" in event:
            yield from self._stop(event["contentBlockStop"].get("contentBlockIndex"))
        elif "messageStop" in event:
            yield from self._message_stop(event["messageStop"].get("stopReason"))

    def _fail(self, text: str) -> Iterator[bytes]:
        self.finished = True
        code, message = classify_error(text)
        yield sse("error", {"code": code, "message": message})

    def _start(self, block: dict[str, Any]) -> Iterator[bytes]:
        index = block.get("contentBlockIndex", 0)
        start = block.get("start") or {}
        if "toolUse" in start:
            yield from self._flush()
            use = start["toolUse"]
            name = _bare(str(use.get("name", "")))
            tool_use_id = str(use.get("toolUseId", ""))
            self.blocks[index] = _Block("tool", tool_use_id, name)
            self.names[tool_use_id] = name
            yield sse("tool", {"name": name, "status": "started"})
        elif "toolResult" in start:
            tool_use_id = str(start["toolResult"].get("toolUseId", ""))
            self.blocks[index] = _Block("result", tool_use_id, self.names.get(tool_use_id, ""))

    def _delta(self, block: dict[str, Any]) -> Iterator[bytes]:
        index = block.get("contentBlockIndex", 0)
        delta = block.get("delta") or {}
        if "text" in delta:
            yield from self._text(str(delta["text"]))
        elif "toolUse" in delta and index in self.blocks:
            self.blocks[index].text += str(delta["toolUse"].get("input", ""))
        elif "toolResult" in delta and index in self.blocks:
            self.blocks[index].parts.extend(delta["toolResult"])

    def _text(self, text: str) -> Iterator[bytes]:
        self.text_seen += text
        if self.held:
            self.held += text
            return
        brace = text.find("{")
        if brace < 0:
            yield from self._token(text)
            return
        yield from self._token(text[:brace])
        self.held = text[brace:]

    def _stop(self, index: int | None) -> Iterator[bytes]:
        block = self.blocks.pop(index, None) if index is not None else None
        if block is None:
            return
        if block.kind == "tool":
            try:
                parsed = json.loads(block.text) if block.text else {}
            except ValueError:
                parsed = {}
            self.inputs[block.tool_use_id] = parsed if isinstance(parsed, dict) else {}
            if block.name == CONFIRM_NAME:
                self.confirm = {
                    "tool_use_id": block.tool_use_id,
                    "input": self.inputs[block.tool_use_id],
                }
            return
        result = _json_parts(block.parts)
        if not isinstance(result, dict):
            result = {}
        refused = result.get("refused") is True
        yield sse("tool", {"name": block.name, "status": "finished", "refused": refused})
        if refused:
            yield _refusal_event(result.get("rule"), "tool", result.get("message"))
        if "pending_action_id" in result:
            if isinstance(result["pending_action_id"], str):
                self.proposed.append(result["pending_action_id"])
            tool_input = self.inputs.get(block.tool_use_id, {})
            yield sse(
                "pending_action",
                {
                    "action_id": result["pending_action_id"],
                    "machine_id": result.get("machine_id"),
                    "ticket_id": tool_input.get("ticket_id"),
                    "status": result.get("status"),
                    "expires_at": result.get("expires_at"),
                },
            )

    def _message_stop(self, reason: str | None) -> Iterator[bytes]:
        if reason == "tool_use":
            yield from self._flush()
            if self.confirm is not None:
                self.finished = True
                if not (yield from self._checked()):
                    return
                action_id = self.confirm["input"].get("pending_action_id")
                self._store_pending(self.confirm["tool_use_id"], action_id)
                yield sse("done", {"session_id": self.session_id, "awaiting_approval": True})
            return
        if reason == "end_turn":
            self.finished = True
            if not (yield from self._checked()):
                return
            yield from self._decision()
            yield sse("done", {"session_id": self.session_id, "awaiting_approval": False})
        elif reason == "content_filtered":
            self.finished = True
            yield from self._flush()
            intervened, rule = _apply_guardrail("OUTPUT", self.emitted or " ")
            self._guardrail_stop(rule if intervened else None)
            yield _refusal_event(rule if intervened else None, "guardrail")
            yield sse("done", {"session_id": self.session_id, "awaiting_approval": False})
        elif reason in ("max_iterations_exceeded", "max_tokens", "max_output_tokens_exceeded"):
            self.finished = True
            yield sse("error", {"code": "limit_reached", "message": "The agent hit its limit."})
        elif reason == "timeout_exceeded":
            self.finished = True
            yield sse("error", {"code": "timeout", "message": "The agent took too long."})

    def _checked(self) -> Generator[bytes, None, bool]:
        """Check the turn's text if this mapper holds it back; release it only when it passes."""
        if not self.checking:
            return True
        if self.text_seen.strip():
            try:
                intervened, rule = _apply_guardrail("OUTPUT", self.text_seen)
            except Exception as error:  # fail closed: unchecked text is never shown
                _log_failure(error)
                self.finished = True
                self.queued.clear()
                audit.write(self.session_id, "guardrail_failed", self.route, None, "error")
                self._cancel_proposals()
                yield sse(
                    "error",
                    {"code": "stream_failed", "message": "The agent did not answer. Try again."},
                )
                return False
            if intervened:
                self.finished = True
                self.queued.clear()
                self._guardrail_stop(rule)
                yield _refusal_event(rule, "guardrail")
                yield sse("done", {"session_id": self.session_id, "awaiting_approval": False})
                return False
        self.checking = False
        queued, self.queued = self.queued, []
        yield from queued
        return True

    def _guardrail_stop(self, rule: str | None) -> None:
        audit.write(self.session_id, "guardrail_refused", self.route, rule, "refused")
        self._cancel_proposals()

    def _cancel_proposals(self) -> None:
        """Cancel every restart this turn proposed or paused on that is still PENDING."""
        ids = list(self.proposed)
        if self.confirm is not None and isinstance(
            self.confirm["input"].get("pending_action_id"), str
        ):
            ids.append(self.confirm["input"]["pending_action_id"])
        for action_id in dict.fromkeys(ids):
            if _pending_status(action_id) == "PENDING":
                cancel_action(
                    self.caller.technician,
                    action_id,
                    session_id=self.session_id,
                    reason="guardrail",
                )

    def _store_pending(self, tool_use_id: str, action_id: Any) -> None:
        if not isinstance(action_id, str):
            return
        _sessions().update_item(
            Key={"technician_id": self.caller.technician, "session_id": self.session_id},
            UpdateExpression="SET pending_tool_use_id = :t, pending_action_id = :a",
            ExpressionAttributeValues={":t": tool_use_id, ":a": action_id},
        )

    def _decision(self) -> Iterator[bytes]:
        held, self.held = self.held, ""
        candidate = held.strip()
        if candidate.endswith("```"):
            candidate = candidate[:-3].strip()
        decision = None
        if candidate:
            try:
                decision = validate_decision(json.loads(candidate), _pending_status)
            except ValueError:
                decision = None
        if decision is not None:
            yield sse("decision", {**decision, "unstructured": False})
            return
        yield from self._token(held)
        yield sse("decision", {"unstructured": True})


def _tools(caller: Caller, session_id: str) -> list[dict[str, Any]]:
    return [
        {
            "type": "remote_mcp",
            "name": GATEWAY_TOOL,
            "config": {
                "remoteMcp": {
                    "url": _env("GATEWAY_URL"),
                    "headers": {
                        "x-modisa-identity": caller.token,
                        "x-modisa-session": session_id,
                    },
                    "outboundAuth": {"awsIam": {"service": "bedrock-agentcore"}},
                }
            },
        },
        {
            "type": "inline_function",
            "name": CONFIRM_NAME,
            "config": {
                "inlineFunction": {
                    "description": CONFIRM_TOOL["description"],
                    "inputSchema": CONFIRM_TOOL["inputSchema"],
                }
            },
        },
    ]


def _run_harness(
    caller: Caller, session_id: str, messages: list[dict[str, Any]], route: str
) -> Iterator[bytes]:
    mapper = StreamMapper(session_id, caller, route=route, check_output=_checks_output())
    try:
        response = _agentcore_client().invoke_harness(
            harnessArn=_env("HARNESS_ARN"),
            runtimeSessionId=session_id,
            messages=messages,
            tools=_tools(caller, session_id),
            allowedTools=[f"@{GATEWAY_TOOL}", f"@{CONFIRM_NAME}"],
        )
        for event in response["stream"]:
            yield from mapper.feed(event)
            if mapper.finished:
                return
    except Exception as error:  # the stream may raise anything; only its type is logged
        _log_failure(error)
        code, message = classify_error(_error_text(error))
        yield sse("error", {"code": code, "message": message})
        return
    yield sse("error", {"code": "stream_failed", "message": "The agent did not answer. Try again."})


def _sse_response(chunks: Iterator[bytes]) -> Response:
    headers = {"content-type": "text/event-stream", "cache-control": "no-cache"}
    return Response(200, headers, stream=chunks)


# Routes


def _chat(caller: Caller, event: dict[str, Any]) -> Response:
    body = _decode_body(event)
    message = _check_message(body)
    ticket_id = _optional_text(body, "ticket_id", _ID)
    requested = body.get("session_id")
    if requested is not None and (
        not isinstance(requested, str) or not _SESSION_ID.fullmatch(requested)
    ):
        raise BadRequest("session_id is not valid")
    retry = _take_rate_slot(caller)
    if retry is not None:
        return json_response(429, {"error": "rate_limited", "retry_after_s": retry})
    if requested is not None:
        if _own_session(caller, requested) is None:
            raise BadRequest("unknown session_id")
        session_id = requested
    else:
        session_id = _new_session(caller)
    text = f"Ticket {ticket_id}: {message}" if ticket_id else message

    def generate() -> Iterator[bytes]:
        yield sse("session", {"session_id": session_id})
        try:
            intervened, rule = _apply_guardrail("INPUT", message)
        except Exception as error:
            _log_failure(error)
            yield sse(
                "error",
                {"code": "stream_failed", "message": "The agent did not answer. Try again."},
            )
            return
        if intervened:
            audit.write(session_id, "guardrail_refused", "chat", rule, "refused")
            yield _refusal_event(rule, "guardrail")
            yield sse("done", {"session_id": session_id, "awaiting_approval": False})
            return
        yield from _run_harness(
            caller, session_id, [{"role": "user", "content": [{"text": text}]}], "chat"
        )

    return _sse_response(generate())


def _resume(caller: Caller, event: dict[str, Any]) -> Response:
    body = _decode_body(event)
    session_id = body.get("session_id")
    action_id = body.get("action_id")
    if not isinstance(session_id, str) or not _SESSION_ID.fullmatch(session_id):
        raise BadRequest("session_id is not valid")
    if not isinstance(action_id, str) or not _ACTION_ID.fullmatch(action_id):
        raise BadRequest("action_id is not valid")
    retry = _take_rate_slot(caller)
    if retry is not None:
        return json_response(429, {"error": "rate_limited", "retry_after_s": retry})
    row = _own_session(caller, session_id)
    if row is None:
        raise BadRequest("unknown session_id")
    tool_use_id = row.get("pending_tool_use_id")
    if row.get("pending_action_id") != action_id or not tool_use_id:
        raise BadRequest("no pending action for this session")
    item = (
        _table(TableNames.from_env().pending_actions)
        .get_item(Key={"action_id": action_id}, ConsistentRead=True)
        .get("Item")
    )
    if not item or item.get("technician_id") != caller.technician:
        raise BadRequest("no pending action for this session")
    try:
        _sessions().update_item(
            Key={"technician_id": caller.technician, "session_id": session_id},
            UpdateExpression="REMOVE pending_tool_use_id, pending_action_id",
            ConditionExpression="pending_action_id = :a",
            ExpressionAttributeValues={":a": action_id},
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        raise BadRequest("no pending action for this session") from error
    status = str(item.get("status", "UNKNOWN"))
    message = {
        "role": "user",
        "content": [
            {
                "toolResult": {
                    "toolUseId": tool_use_id,
                    "content": [{"json": {"pending_action_id": action_id, "status": status}}],
                    "status": "success",
                }
            }
        ],
    }

    def generate() -> Iterator[bytes]:
        yield sse("session", {"session_id": session_id})
        yield from _run_harness(caller, session_id, [message], "resume")

    return _sse_response(generate())


def _action(caller: Caller, event: dict[str, Any], action_id: str, name: str) -> Response:
    if not _ACTION_ID.fullmatch(action_id):
        raise BadRequest("action_id is not valid")
    body = _decode_body(event)
    session_id = caller.audit_session
    requested = body.get("session_id")
    if (
        isinstance(requested, str)
        and _SESSION_ID.fullmatch(requested)
        and _own_session(caller, requested) is not None
    ):
        session_id = requested
    result = call_endpoint(
        name,
        {"technician_id": caller.technician, "action_id": action_id, "session_id": session_id},
    )
    return json_response(200, result)


def _fleet(caller: Caller, lab_id: str | None) -> Response:
    session = caller.audit_session
    if lab_id is not None:
        return json_response(
            200, lookups.list_lab_machines(caller.technician, lab_id, session_id=session)
        )
    labs = []
    for lab in caller.row.get("labs", []):
        result = lookups.list_lab_machines(caller.technician, lab, session_id=session)
        labs.append({"lab_id": lab, "machines": result.get("machines", [])})
    return json_response(200, {"labs": labs})


def _audit(caller: Caller, params: dict[str, str]) -> Response:
    session_id = params.get("session_id")
    if session_id is None:
        items: list[dict[str, Any]] = []
        query: dict[str, Any] = {
            "KeyConditionExpression": "technician_id = :t AND begins_with(session_id, :p)",
            "ExpressionAttributeValues": {":t": caller.technician, ":p": "sess-"},
        }
        while True:
            page = _sessions().query(**query)
            items.extend(page["Items"])
            if "LastEvaluatedKey" not in page:
                break
            query["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        sessions = [
            {"session_id": i["session_id"], "created_at": i.get("created_at")} for i in items
        ]
        return json_response(200, {"sessions": sessions})
    if not _SESSION_ID.fullmatch(session_id) or _own_session(caller, session_id) is None:
        return json_response(404, {"error": "not_found"})
    entries = [
        {"ts": e.ts_seq, "event": e.event, "tool": e.tool, "rule": e.rule, "outcome": e.outcome}
        for e in audit.read(session_id)
    ]
    return json_response(200, {"entries": entries})


def _route(caller: Caller, method: str, path: str, event: dict[str, Any]) -> Response:
    session = caller.audit_session
    params = event.get("queryStringParameters") or {}
    if method == "POST":
        if path == "/api/chat":
            return _chat(caller, event)
        if path == "/api/chat/resume":
            return _resume(caller, event)
        matched = _ROUTE_ACTION.match(path)
        if matched:
            return _action(caller, event, matched.group(1), matched.group(2))
    elif method == "GET":
        if path == "/api/me":
            labs = caller.row.get("labs", [])
            name = caller.row.get("display_name") or caller.technician
            return json_response(
                200, {"technician_id": caller.technician, "display_name": name, "labs": labs}
            )
        if path == "/api/tickets":
            return json_response(
                200, lookups.list_my_tickets(caller.technician, session_id=session)
            )
        if path.startswith("/api/tickets/") and _ID.fullmatch(path[13:]):
            return json_response(
                200, lookups.get_ticket(caller.technician, path[13:], session_id=session)
            )
        if path == "/api/fleet":
            return _fleet(caller, None)
        if path.startswith("/api/fleet/") and _ID.fullmatch(path[11:]):
            return _fleet(caller, path[11:])
        if path == "/api/audit":
            return _audit(caller, params)
    return json_response(404, {"error": "not_found"})


def handle(event: dict[str, Any]) -> Response:
    headers = {str(k).lower(): str(v) for k, v in (event.get("headers") or {}).items()}
    http = (event.get("requestContext") or {}).get("http") or {}
    method = str(http.get("method", event.get("httpMethod", ""))).upper()
    path = str(event.get("rawPath", ""))
    try:
        caller = authenticate(headers)
        if caller is None:
            return json_response(401, {"error": "unauthorized"})
        return _route(caller, method, path, event)
    except BadRequest as error:
        if error.status == 413:
            return json_response(413, {"error": "too_large"})
        return json_response(error.status, {"error": "bad_request", "message": error.message})
    except Exception as error:
        _log_failure(error)
        return json_response(500, {"error": "internal"})

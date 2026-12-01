"""Audit and outcome hooks around every model tool call.

These are second layers behind the tool code: the tools refuse and audit on their own. The hooks
add the request audit row, a shape check on the arguments, a per-session refusal counter and the
per-turn outcome ledger that the final check reads. Synthetic fleet; nothing here changes data.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from strands import Agent
from strands.hooks import AfterToolCallEvent, BeforeToolCallEvent, HookProvider, HookRegistry

from agent import audit
from agent.decision import ToolOutcome
from agent.tools import MODEL_TOOL_NAMES

AUDITED_KEY = "modisa_audited"
LEDGER_KEY = "modisa_outcomes"
REFUSALS_KEY = "modisa_refusals"
_DENIED = "DENIED:"


def refusal_count(agent: Agent) -> int:
    """Refusals seen in this session (R11 counts them; it persists with the session)."""
    return int(agent.state.get(REFUSALS_KEY) or 0)


def read_ledger(agent: Agent) -> list[ToolOutcome]:
    return [ToolOutcome(**row) for row in agent.state.get(LEDGER_KEY) or []]


def _shape_problem(event: BeforeToolCallEvent) -> str | None:
    """Why the arguments do not fit the tool's schema, or None."""
    if event.selected_tool is None:
        return "unknown tool"
    schema = event.selected_tool.tool_spec["inputSchema"]["json"]
    args = event.tool_use.get("input")
    if not isinstance(args, dict):
        return "input is not an object"
    properties = schema.get("properties", {})
    missing = [key for key in schema.get("required", []) if key not in args]
    if missing:
        return "missing: " + ", ".join(missing)
    extra = [key for key in args if key not in properties]
    if extra:
        return "unexpected: " + ", ".join(sorted(extra))
    bad = [key for key, value in args.items() if not isinstance(value, str)]
    if bad:
        return "not a string: " + ", ".join(sorted(bad))
    return None


class ModisaHooks(HookProvider):
    def __init__(self, identity: str, session_id: str) -> None:
        self.identity = identity
        self.session_id = session_id

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeToolCallEvent, self.before_tool)
        registry.add_callback(AfterToolCallEvent, self.after_tool)

    def before_tool(self, event: BeforeToolCallEvent) -> None:
        name = event.tool_use["name"]
        if name not in MODEL_TOOL_NAMES:
            return
        agent = event.agent
        seen: list[str] = list(agent.state.get(AUDITED_KEY) or [])
        tool_use_id = event.tool_use["toolUseId"]
        if tool_use_id in seen:
            return  # an interrupted call runs again on resume; it is audited once
        agent.state.set(AUDITED_KEY, [*seen, tool_use_id])
        problem = _shape_problem(event)
        if problem is None:
            audit.write(self.session_id, "tool_request", name, None, "requested")
            return
        event.cancel_tool = json.dumps({"error": "bad_arguments", "detail": problem})
        audit.write(self.session_id, "tool_request", name, None, "cancelled_bad_shape")

    def after_tool(self, event: AfterToolCallEvent) -> None:
        name = event.tool_use["name"]
        if name not in MODEL_TOOL_NAMES:
            return
        outcome = self._outcome(event, name)
        agent = event.agent
        ledger = list(agent.state.get(LEDGER_KEY) or [])
        agent.state.set(LEDGER_KEY, [*ledger, asdict(outcome)])
        if outcome.refused:
            count = refusal_count(agent) + 1
            agent.state.set(REFUSALS_KEY, count)
            audit.write(self.session_id, "refusal_count", name, outcome.rule, str(count))

    def _outcome(self, event: AfterToolCallEvent, name: str) -> ToolOutcome:
        args = event.tool_use.get("input")
        machine_id = args.get("machine_id") if isinstance(args, dict) else None
        machine_id = machine_id if isinstance(machine_id, str) else None
        cancel = event.cancel_message
        if cancel is not None:
            if cancel.startswith(_DENIED):
                parsed = _parse(cancel.removeprefix(_DENIED).strip()) or {}
                rule = parsed.get("rule") if isinstance(parsed.get("rule"), str) else None
                return ToolOutcome(name, True, rule, None, machine_id, "intervention")
            return ToolOutcome(name, False, None, None, machine_id, "shape_check", failed=True)
        content = event.result.get("content") or [{}]
        text = _parse(str(content[0].get("text", "")))
        parsed = text or {}
        failed = (
            event.exception is not None
            or event.result.get("status") == "error"
            or text is None
            or "error" in parsed
        )
        refused = parsed.get("refused") is True
        rule = parsed.get("rule") if refused and isinstance(parsed.get("rule"), str) else None
        pending = parsed.get("pending_action_id")
        if parsed.get("status") != "PENDING" or not isinstance(pending, str):
            pending = None
        if machine_id is None and isinstance(parsed.get("machine_id"), str):
            machine_id = parsed["machine_id"]
        return ToolOutcome(name, refused, rule, pending, machine_id, "tool", failed=failed)


def _parse(text: str) -> dict[str, Any] | None:
    """The JSON object in a tool result's text, or None when it is anything else."""
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None

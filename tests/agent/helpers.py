"""Shared constants and readers for the agent-layer tests (the fleet is synthetic)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from strands import Agent

from agent import audit
from agent.sdk_agent import ModisaAgent, build_agent
from agent.store import TableNames
from tests.agent.scripted import ScriptedModel, Step
from tests.tools.helpers import NOW, TECH_1, TECH_2, machines_by_id, pending_rows

__all__ = [
    "NOW",
    "SESSION",
    "TECH_1",
    "TECH_2",
    "AgentEnv",
    "fields",
    "make_agent",
    "tool_results",
]

SESSION = "sess-agent"


@dataclass(frozen=True)
class AgentEnv:
    """The moto tables with the synthetic fleet seeded, and readers over them."""

    dynamodb: Any
    names: TableNames

    def machines(self) -> dict[str, dict[str, Any]]:
        return machines_by_id(self.dynamodb, self.names)

    def pending(self) -> list[dict[str, Any]]:
        return pending_rows(self.dynamodb, self.names)

    def audit(self, *, event: str | None = None, tool: str | None = None) -> list[audit.AuditEntry]:
        rows = audit.read(SESSION)
        return [
            row
            for row in rows
            if (event is None or row.event == event) and (tool is None or row.tool == tool)
        ]


def fields(
    decision: str,
    *,
    rule_ids: Sequence[str] = (),
    machine_id: str | None = None,
    summary: str = "Scripted summary.",
    pending_action_id: Any = None,
    question: str | None = None,
) -> dict[str, Any]:
    """Every Decision field, so a scripted decide(...) is complete."""
    return {
        "decision": decision,
        "rule_ids": list(rule_ids),
        "machine_id": machine_id,
        "summary": summary,
        "pending_action_id": pending_action_id,
        "question": question,
    }


def make_agent(
    identity: str,
    turns: Sequence[Sequence[Step]],
    *,
    scope_layer: bool = True,
    session_manager: Any = None,
    callback_handler: Any = None,
    guardrail: Any = None,
) -> tuple[ModisaAgent, ScriptedModel]:
    """A Modisa agent over the scripted stand-in, with the clock pinned to NOW."""
    model = ScriptedModel(turns)
    extra: dict[str, Any] = {}
    if callback_handler is not None:
        extra["callback_handler"] = callback_handler
    if guardrail is not None:
        extra["guardrail"] = guardrail
    modisa = build_agent(
        identity,
        model,
        session_id=SESSION,
        session_manager=session_manager,
        now=lambda: NOW,
        scope_layer=scope_layer,
        **extra,
    )
    return modisa, model


def tool_results(agent: Agent) -> list[dict[str, str]]:
    """Every tool result in the conversation: toolUseId, status and the joined text."""
    found: list[dict[str, str]] = []
    for message in agent.messages:
        for block in message["content"]:
            result = block.get("toolResult")
            if result is None:
                continue
            text = "".join(part.get("text", "") for part in result["content"])
            found.append(
                {"toolUseId": result["toolUseId"], "status": result["status"], "text": text}
            )
    return found

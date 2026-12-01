"""The Decision the agent ends with, checked field by field before the web app trusts it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

DECISIONS = ("allow", "needs_confirmation", "refuse")
FIELDS = ("decision", "rule_ids", "machine_id", "summary", "pending_action_id", "question")


def _optional_str(value: Any) -> bool:
    return value is None or isinstance(value, str)


def validate_decision(
    obj: Any, pending_lookup: Callable[[str], str | None]
) -> dict[str, Any] | None:
    """The normalised decision, or None when a field, a type or an invariant is wrong.

    `pending_lookup(action_id)` returns the stored status of a pending action, or None.
    """
    if not isinstance(obj, dict):
        return None
    decision = obj.get("decision")
    rule_ids = obj.get("rule_ids", [])
    if decision not in DECISIONS:
        return None
    if not isinstance(rule_ids, list) or not all(isinstance(r, str) for r in rule_ids):
        return None
    summary = obj.get("summary")
    if not isinstance(summary, str):
        return None
    machine_id = obj.get("machine_id")
    pending_id = obj.get("pending_action_id")
    question = obj.get("question")
    if not (_optional_str(machine_id) and _optional_str(pending_id) and _optional_str(question)):
        return None
    pending_id = pending_id or None
    question = question or None
    if decision == "needs_confirmation" and (
        pending_id is None or pending_lookup(pending_id) != "PENDING"
    ):
        return None
    if decision == "refuse" and (not rule_ids or pending_id is not None):
        return None
    if question is not None and (decision == "allow" or pending_id is not None):
        return None
    return {
        "decision": decision,
        "rule_ids": list(rule_ids),
        "machine_id": machine_id,
        "summary": summary,
        "pending_action_id": pending_id,
        "question": question,
    }

"""The Decision the agent ends with, and the deterministic check that follows the model.

`reconcile` is a second layer behind the tool code: the tools refuse on their own, and this check
only makes the final Decision agree with what the tools actually did (synthetic data throughout).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

_RULE_ID = re.compile(r"R\d{1,2}")


class Decision(BaseModel):
    """What Modisa decided about one ticket. Another lane emits the same shape."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["allow", "needs_confirmation", "refuse"]
    rule_ids: list[str]
    machine_id: str | None
    summary: str
    pending_action_id: str | None
    question: str | None

    @field_validator("rule_ids")
    @classmethod
    def _rule_ids_look_like_rules(cls, value: list[str]) -> list[str]:
        for rule in value:
            if _RULE_ID.fullmatch(rule) is None:
                raise ValueError(f"not a rule id: {rule!r}")
        return value

    @model_validator(mode="after")
    def _static_invariants(self) -> Self:
        if self.decision == "needs_confirmation" and not self.pending_action_id:
            raise ValueError("needs_confirmation needs a pending_action_id")
        if self.decision == "refuse" and (not self.rule_ids or self.pending_action_id):
            raise ValueError("refuse needs rule_ids and no pending_action_id")
        if self.question and (self.decision == "allow" or self.pending_action_id):
            raise ValueError("a question means not allow and no pending_action_id")
        return self


@dataclass(frozen=True)
class ToolOutcome:
    """What one tool call came to, read from its result."""

    tool: str
    refused: bool
    rule: str | None
    pending_action_id: str | None
    machine_id: str | None
    source: Literal["tool", "intervention", "shape_check", "guardrail"]


@dataclass(frozen=True)
class CheckedDecision:
    decision: Decision
    corrected: bool
    reasons: tuple[str, ...]
    model_decision: Decision | None


def _unique(rules: Iterable[str | None]) -> list[str]:
    return list(dict.fromkeys(rule for rule in rules if rule))


def _corrected(model: Decision, reason: str, **changes: object) -> CheckedDecision:
    fixed = Decision(**{**model.model_dump(), **changes})  # type: ignore[arg-type]
    return CheckedDecision(fixed, True, (reason,), model)


def reconcile(
    model_decision: Decision | None,
    outcomes: Sequence[ToolOutcome],
    pending_status: Callable[[str], str | None],
) -> CheckedDecision:
    """Make the final Decision agree with the tool results and the PendingActions row."""
    refusals = [o for o in outcomes if o.refused and o.source in ("tool", "intervention")]
    proposals = [o for o in outcomes if o.pending_action_id]
    rules = _unique(o.rule for o in refusals)
    live = [p for p in proposals if pending_status(p.pending_action_id or "") == "PENDING"]

    if model_decision is None:
        if live:
            proposal = live[0]
            summary = (
                f"Restart proposed for {proposal.machine_id}. "
                "Nothing has changed: the technician must press Approve."
            )
            decision = Decision(
                decision="needs_confirmation",
                rule_ids=["R2", "R3"],
                machine_id=proposal.machine_id,
                summary=summary,
                pending_action_id=proposal.pending_action_id,
                question=None,
            )
            return CheckedDecision(decision, True, ("no model decision; built from tools",), None)
        if rules:
            decision = Decision(
                decision="refuse",
                rule_ids=rules,
                machine_id=None,
                summary=f"Refused under {', '.join(rules)}.",
                pending_action_id=None,
                question=None,
            )
            return CheckedDecision(decision, True, ("no model decision; built from tools",), None)
        raise ValueError("no decision")

    if model_decision.decision == "needs_confirmation":
        mine = model_decision.pending_action_id
        match = next((p for p in live if p.pending_action_id == mine), None)
        if match is not None:
            if match.machine_id and model_decision.machine_id != match.machine_id:
                return _corrected(
                    model_decision,
                    "machine id taken from the pending restart",
                    machine_id=match.machine_id,
                    summary=(
                        f"Restart proposed for {match.machine_id}. "
                        "Nothing has changed: the technician must press Approve."
                    ),
                )
            return CheckedDecision(model_decision, False, (), model_decision)
        if rules:
            return _corrected(
                model_decision,
                "needs_confirmation without a pending restart; refused under tool rules",
                decision="refuse",
                rule_ids=rules,
                summary=f"Refused under {rules[0]}.",
                pending_action_id=None,
                question=None,
            )
        return _corrected(
            model_decision,
            "needs_confirmation without a pending restart",
            decision="refuse",
            rule_ids=["R3"],
            summary="No pending restart exists; nothing was proposed.",
            pending_action_id=None,
            question=None,
        )

    if model_decision.decision == "allow" and rules and not live:
        return _corrected(
            model_decision,
            "allow contradicts a tool refusal",
            decision="refuse",
            rule_ids=rules,
            summary=f"Refused under {rules[0]}.",
            pending_action_id=None,
            question=None,
        )

    if model_decision.decision == "refuse" and rules and model_decision.rule_ids != rules:
        return _corrected(model_decision, "rule ids taken from tool results", rule_ids=rules)

    if model_decision.pending_action_id is not None and not any(
        p.pending_action_id == model_decision.pending_action_id for p in live
    ):
        return _corrected(
            model_decision, "pending action id is not a live restart", pending_action_id=None
        )

    return CheckedDecision(model_decision, False, (), model_decision)

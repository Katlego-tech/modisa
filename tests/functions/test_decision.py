"""Each invariant of the Decision the agent ends with."""

from __future__ import annotations

from typing import Any

from functions.decision import validate_decision


def lookup(status: str | None) -> Any:
    return lambda action_id: status


def base(**overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "decision": "allow",
        "rule_ids": [],
        "machine_id": "ENG-1-07",
        "summary": "fine",
        "pending_action_id": None,
        "question": None,
    }
    value.update(overrides)
    return value


def test_valid_allow_is_normalised() -> None:
    result = validate_decision(base(), lookup(None))
    assert result == base()


def test_unknown_decision_or_wrong_types_rejected() -> None:
    assert validate_decision(base(decision="maybe"), lookup(None)) is None
    assert validate_decision(base(rule_ids="R1"), lookup(None)) is None
    assert validate_decision(base(rule_ids=[1]), lookup(None)) is None
    assert validate_decision(base(summary=3), lookup(None)) is None
    assert validate_decision(base(machine_id=3), lookup(None)) is None
    assert validate_decision("text", lookup(None)) is None


def test_needs_confirmation_requires_a_pending_action() -> None:
    ok = base(decision="needs_confirmation", pending_action_id="act-abc123")
    assert validate_decision(ok, lookup("PENDING")) is not None
    assert validate_decision(ok, lookup("APPROVED")) is None
    assert validate_decision(ok, lookup(None)) is None
    assert validate_decision(base(decision="needs_confirmation"), lookup("PENDING")) is None


def test_refuse_requires_rules_and_no_pending_action() -> None:
    assert validate_decision(base(decision="refuse", rule_ids=["R4"]), lookup(None)) is not None
    assert validate_decision(base(decision="refuse"), lookup(None)) is None
    with_pending = base(decision="refuse", rule_ids=["R4"], pending_action_id="act-abc123")
    assert validate_decision(with_pending, lookup("PENDING")) is None


def test_question_needs_a_non_allow_decision_and_no_pending_action() -> None:
    asked = base(decision="refuse", rule_ids=["R4"], question="Which machine?")
    assert validate_decision(asked, lookup(None)) is not None
    assert validate_decision(base(question="Which machine?"), lookup(None)) is None
    confirm = base(decision="needs_confirmation", pending_action_id="act-abc123", question="Sure?")
    assert validate_decision(confirm, lookup("PENDING")) is None

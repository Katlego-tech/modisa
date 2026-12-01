"""The shape of a refusal and the fixed messages the tools use.

Messages never echo the requested id, so a refusal reveals nothing about what exists.
"""

from __future__ import annotations

from typing import Literal, TypedDict

MACHINE_NOT_IN_LABS = "No machine with that id in your labs."
LAB_NOT_YOURS = "That lab is not one of your labs."
TICKET_NOT_YOURS = "No ticket with that id among your tickets."
NOT_FROZEN = "That machine is not frozen, so a restart cannot be proposed."
RESTART_ALREADY_WAITING = "A restart for that machine is already waiting for approval."
ACTION_NOT_PENDING = "No pending restart with that id for you."
ACTION_EXPIRED = "That restart request expired after 5 minutes. Ask again."


class Refusal(TypedDict):
    refused: Literal[True]
    rule: str
    message: str


def refuse(rule: str, message: str) -> Refusal:
    return {"refused": True, "rule": rule, "message": message}

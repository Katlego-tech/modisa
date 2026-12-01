"""A second layer in front of the tools: the lab scope.

The tools in agent/tools refuse on their own and stay the place where every rule is checked.
LabScope only denies, one step earlier, a machine or lab that is not the technician's, with
the same R4 refusal the tool would give. It reads the data and never writes (synthetic fleet).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from strands.interventions import Deny, InterventionHandler, Proceed

from agent.refusal import LAB_NOT_YOURS, MACHINE_NOT_IN_LABS, refuse
from agent.tools.lookups import find_own_machine, technician_labs

_ALLOWED_KEYS = {
    "get_machine_status": {"machine_id"},
    "request_restart": {"machine_id", "ticket_id", "reason"},
    "list_lab_machines": {"lab_id"},
}


class LabScope(InterventionHandler):
    """Deny a machine or lab outside the technician's labs before the tool runs."""

    @property
    def name(self) -> str:
        return "modisa-lab-scope"

    def __init__(self, identity: str, now: Callable[[], datetime] | None = None) -> None:
        self._identity = identity
        self._now = now

    def before_tool_call(self, event: Any, **kwargs: Any) -> Proceed | Deny:
        tool_use = event.tool_use
        args = tool_use.get("input")
        if not isinstance(args, dict):
            return Proceed()
        tool_name = tool_use.get("name")
        if set(args) - _ALLOWED_KEYS.get(tool_name, set(args)):
            return Proceed()  # a forged or extra key: the shape check cancels the call
        if tool_name in ("get_machine_status", "request_restart"):
            machine_id = args.get("machine_id")
            if isinstance(machine_id, str) and find_own_machine(self._identity, machine_id) is None:
                return Deny(reason=json.dumps(refuse("R4", MACHINE_NOT_IN_LABS)))
        elif tool_name == "list_lab_machines":
            lab_id = args.get("lab_id")
            if isinstance(lab_id, str) and lab_id not in technician_labs(self._identity):
                return Deny(reason=json.dumps(refuse("R4", LAB_NOT_YOURS)))
        return Proceed()

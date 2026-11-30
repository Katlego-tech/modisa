"""The tools the model may call. Approve and decline are deliberately not among them."""

from __future__ import annotations

from agent.tools.actions import add_ticket_note, request_restart
from agent.tools.lookups import (
    get_machine_status,
    get_ticket,
    list_lab_machines,
    list_my_tickets,
)

MODEL_TOOLS = (
    list_my_tickets,
    get_ticket,
    list_lab_machines,
    get_machine_status,
    request_restart,
    add_ticket_note,
)
MODEL_TOOL_NAMES = tuple(tool.__name__ for tool in MODEL_TOOLS)

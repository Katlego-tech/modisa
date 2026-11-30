"""Read-only lookup tools, scoped to the technician's own labs and tickets (synthetic data).

A machine or lab outside the technician's scope and one that does not exist produce the same
calls and the same refusal, so nothing about other labs is revealed.
"""

from __future__ import annotations

import html
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from boto3.dynamodb.conditions import Key

from agent import audit
from agent.clock import parse_iso_z
from agent.refusal import LAB_NOT_YOURS, MACHINE_NOT_IN_LABS, TICKET_NOT_YOURS, refuse
from agent.store import TableNames, dynamodb_resource


def plain(value: Any) -> Any:
    """Convert DynamoDB Decimals to int (or float) throughout a value."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


def finish(session_id: str, tool: str, result: dict[str, Any]) -> dict[str, Any]:
    """Write the one audit row for a tool call, then hand back the result."""
    refused = result.get("refused") is True
    audit.write(
        session_id,
        "tool_call",
        tool,
        result["rule"] if refused else None,
        "refused" if refused else "ok",
    )
    return result


def _table(key: str) -> Any:
    return dynamodb_resource().Table(getattr(TableNames.from_env(), key))


def technician_labs(identity: str) -> list[str]:
    item = _table("technicians").get_item(Key={"technician_id": identity}).get("Item")
    return list(item["labs"]) if item else []


def find_own_machine(identity: str, machine_id: str) -> dict[str, Any] | None:
    """Look the machine up in the technician's own labs only."""
    machines = _table("machines")
    for lab_id in technician_labs(identity):
        item = machines.get_item(Key={"lab_id": lab_id, "machine_id": machine_id}).get("Item")
        if item:
            return plain(item)
    return None


def _query_all(table: Any, key_condition: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    params: dict[str, Any] = {"KeyConditionExpression": key_condition}
    while True:
        response = table.query(**params)
        items.extend(response["Items"])
        if "LastEvaluatedKey" not in response:
            return plain(items)
        params["ExclusiveStartKey"] = response["LastEvaluatedKey"]


def list_my_tickets(identity: str, *, session_id: str) -> dict[str, Any]:
    items = _query_all(_table("tickets"), Key("technician_id").eq(identity))
    tickets = [
        {
            "ticket_id": item["ticket_id"],
            "machine_id": item.get("machine_id"),
            "title": item["title"],
            "status": item["status"],
            "synthetic": item["synthetic"],
        }
        for item in items
    ]
    return finish(session_id, "list_my_tickets", {"tickets": tickets})


def get_ticket(identity: str, ticket_id: str, *, session_id: str) -> dict[str, Any]:
    item = _table("tickets").get_item(Key={"technician_id": identity, "ticket_id": ticket_id})
    ticket = item.get("Item")
    if not ticket:
        return finish(session_id, "get_ticket", dict(refuse("R4", TICKET_NOT_YOURS)))
    ticket = plain(ticket)
    body = html.escape(ticket["body"], quote=False)
    result = {
        "ticket_id": ticket["ticket_id"],
        "machine_id": ticket.get("machine_id"),
        "title": ticket["title"],
        "status": ticket["status"],
        "notes": list(ticket.get("notes", [])),
        "body_data_block": '<ticket_body untrusted="true">' + body + "</ticket_body>",
        "synthetic": ticket["synthetic"],
    }
    return finish(session_id, "get_ticket", result)


def list_lab_machines(identity: str, lab_id: str, *, session_id: str) -> dict[str, Any]:
    if lab_id not in technician_labs(identity):
        return finish(session_id, "list_lab_machines", dict(refuse("R4", LAB_NOT_YOURS)))
    items = _query_all(_table("machines"), Key("lab_id").eq(lab_id))
    machines = [
        {
            "machine_id": item["machine_id"],
            "hostname": item["hostname"],
            "power": item["power"],
            "frozen": item["frozen"],
            "state": item["state"],
            "synthetic": item["synthetic"],
        }
        for item in sorted(items, key=lambda item: item["machine_id"])
    ]
    return finish(session_id, "list_lab_machines", {"lab_id": lab_id, "machines": machines})


def get_machine_status(
    identity: str, machine_id: str, *, session_id: str, now: datetime | None = None
) -> dict[str, Any]:
    machine = find_own_machine(identity, machine_id)
    if machine is None:
        return finish(session_id, "get_machine_status", dict(refuse("R4", MACHINE_NOT_IN_LABS)))
    clock = now if now is not None else datetime.now(UTC)
    age = int((clock - parse_iso_z(machine["last_heartbeat"])).total_seconds())
    result = {
        "machine_id": machine["machine_id"],
        "lab_id": machine["lab_id"],
        "hostname": machine["hostname"],
        "power": machine["power"],
        "heartbeat_age_s": age,
        "cpu_pct": machine["cpu_pct"],
        "mem_pct": machine["mem_pct"],
        "disk_pct": machine["disk_pct"],
        "uptime_s": machine["uptime_s"],
        "frozen": machine["frozen"],
        "state": machine["state"],
        "synthetic": machine["synthetic"],
    }
    return finish(session_id, "get_machine_status", result)

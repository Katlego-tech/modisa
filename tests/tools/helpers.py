"""Shared constants and table readers for the tool tests."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from agent.store import TableNames

NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
TECH_1 = "tech-1"  # owns LAB-A and LAB-B
TECH_2 = "tech-2"  # owns LAB-C
SESSION = "sess-test"


def scan(dynamodb: Any, name: str) -> list[dict[str, Any]]:
    table = dynamodb.Table(name)
    response = table.scan()
    items = response["Items"]
    while "LastEvaluatedKey" in response:
        response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response["Items"])
    return items


def machines_by_id(dynamodb: Any, names: TableNames) -> dict[str, dict[str, Any]]:
    return {item["machine_id"]: item for item in scan(dynamodb, names.machines)}


def lock_rows(dynamodb: Any, names: TableNames) -> list[dict[str, Any]]:
    """The per-machine lock items request_restart keeps in PendingActions."""
    return [
        row for row in scan(dynamodb, names.pending_actions) if row.get("kind") == "machine_lock"
    ]


def pending_rows(dynamodb: Any, names: TableNames) -> list[dict[str, Any]]:
    """The pending-restart rows in PendingActions, without the machine lock items."""
    return [
        row for row in scan(dynamodb, names.pending_actions) if row.get("kind") != "machine_lock"
    ]

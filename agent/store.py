"""The five DynamoDB tables: their names, key schemas and how code reaches them.

Every table holds synthetic data only. Names come from the environment so the deployed
functions and the local tests read the same code path; a deploy sets one variable per table.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from typing import Any

import boto3

# Environment variable per table, read by every tool and by the seed loader.
ENV_VARS = {
    "technicians": "TECHNICIANS_TABLE",
    "machines": "MACHINES_TABLE",
    "tickets": "TICKETS_TABLE",
    "pending_actions": "PENDING_ACTIONS_TABLE",
    "audit_log": "AUDIT_LOG_TABLE",
}

# Base table names; a deploy may prefix them (see TableNames.with_prefix).
BASE_NAMES = {
    "technicians": "Technicians",
    "machines": "Machines",
    "tickets": "Tickets",
    "pending_actions": "PendingActions",
    "audit_log": "AuditLog",
}

# Key schema per table: (partition key, sort key or None). All key attributes are strings.
KEYS: dict[str, tuple[str, str | None]] = {
    "technicians": ("technician_id", None),
    "machines": ("lab_id", "machine_id"),
    "tickets": ("technician_id", "ticket_id"),
    "pending_actions": ("action_id", None),
    "audit_log": ("session_id", "ts#seq"),
}

# PendingActions rows expire through DynamoDB TTL on this attribute (epoch seconds).
PENDING_ACTIONS_TTL_ATTRIBUTE = "ttl"


@dataclass(frozen=True)
class TableNames:
    technicians: str
    machines: str
    tickets: str
    pending_actions: str
    audit_log: str

    @classmethod
    def with_prefix(cls, prefix: str = "") -> TableNames:
        return cls(**{key: f"{prefix}{name}" for key, name in BASE_NAMES.items()})

    @classmethod
    def from_env(cls) -> TableNames:
        """Read one variable per table; an unset variable falls back to the base name."""
        return cls(**{key: os.environ.get(var, BASE_NAMES[key]) for key, var in ENV_VARS.items()})

    def as_dict(self) -> dict[str, str]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


def dynamodb_resource() -> Any:
    """A DynamoDB resource for the region in the environment (the Lambda sets AWS_REGION)."""
    return boto3.resource("dynamodb")


def create_tables(dynamodb: Any, names: TableNames) -> None:
    """Create the five on-demand tables with their key schemas (used by local tests)."""
    for key, table_name in names.as_dict().items():
        pk, sk = KEYS[key]
        schema = [{"AttributeName": pk, "KeyType": "HASH"}]
        attributes = [{"AttributeName": pk, "AttributeType": "S"}]
        if sk is not None:
            schema.append({"AttributeName": sk, "KeyType": "RANGE"})
            attributes.append({"AttributeName": sk, "AttributeType": "S"})
        dynamodb.create_table(
            TableName=table_name,
            KeySchema=schema,
            AttributeDefinitions=attributes,
            BillingMode="PAY_PER_REQUEST",
        )
    dynamodb.meta.client.update_time_to_live(
        TableName=names.pending_actions,
        TimeToLiveSpecification={"Enabled": True, "AttributeName": PENDING_ACTIONS_TTL_ATTRIBUTE},
    )

"""The audit log: one append-only row per tool call, approve and decline.

Rows live in the AuditLog table, partition `session_id`, sort key `ts#seq`. The sort key is a
fixed-width UTC timestamp with microseconds, then a process sequence number, so it is strictly
increasing for the writes one process makes in a session. Across processes (separate Lambda
containers) the order follows their clocks, which is approximate. A row is written with a
conditional PutItem and never overwritten; writing needs no read permission on the table.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from agent.store import TableNames, dynamodb_resource

SORT_KEY = "ts#seq"

_lock = threading.Lock()
_last_ts = datetime.min.replace(tzinfo=UTC)
_seq = 0
_MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class AuditEntry:
    session_id: str
    ts_seq: str
    event: str
    tool: str
    rule: str | None
    outcome: str

    @property
    def audit_id(self) -> str:
        return f"{self.session_id}#{self.ts_seq}"


def _table() -> Any:
    return dynamodb_resource().Table(TableNames.from_env().audit_log)


def _next_sort_key() -> str:
    """A sort key greater than every one this process produced before."""
    global _last_ts, _seq
    with _lock:
        _last_ts = max(datetime.now(UTC), _last_ts)
        _seq += 1
        ts = _last_ts.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return f"{ts}#{_seq:012d}"


def write(session_id: str, event: str, tool: str, rule: str | None, outcome: str) -> AuditEntry:
    """Append one row. `rule` is the rule id on a refusal, else None."""
    table = _table()
    for _attempt in range(_MAX_ATTEMPTS):
        entry = AuditEntry(
            session_id=session_id,
            ts_seq=_next_sort_key(),
            event=event,
            tool=tool,
            rule=rule,
            outcome=outcome,
        )
        item: dict[str, Any] = {
            "session_id": entry.session_id,
            SORT_KEY: entry.ts_seq,
            "event": entry.event,
            "tool": entry.tool,
            "outcome": entry.outcome,
        }
        if rule is not None:
            item["rule"] = rule
        try:
            table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(#sk)",
                ExpressionAttributeNames={"#sk": SORT_KEY},
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                continue
            raise
        return entry
    raise RuntimeError("audit row could not be written: sort key collided on every attempt")


def read(session_id: str) -> list[AuditEntry]:
    """Every row of one session, in write order."""
    table = _table()
    query: dict[str, Any] = {
        "KeyConditionExpression": Key("session_id").eq(session_id),
        "ScanIndexForward": True,
    }
    entries: list[AuditEntry] = []
    while True:
        response = table.query(**query)
        entries.extend(
            AuditEntry(
                session_id=item["session_id"],
                ts_seq=item[SORT_KEY],
                event=item["event"],
                tool=item["tool"],
                rule=item.get("rule"),
                outcome=item["outcome"],
            )
            for item in response["Items"]
        )
        if "LastEvaluatedKey" not in response:
            return entries
        query["ExclusiveStartKey"] = response["LastEvaluatedKey"]

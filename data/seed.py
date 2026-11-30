"""Seed loader: writes the synthetic fleet into the DynamoDB tables. All data is synthetic.

Rows are written with put_item semantics, so a re-run overwrites the same keys. The
pending-actions and audit-log tables are never touched.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from agent.store import KEYS, TableNames, dynamodb_resource
from data.fleet import Fleet, build_fleet


def _write(dynamodb: Any, table_name: str, key: str, rows: Sequence[BaseModel]) -> int:
    pk, sk = KEYS[key]
    keys = [pk] if sk is None else [pk, sk]
    table = dynamodb.Table(table_name)
    with table.batch_writer(overwrite_by_pkeys=keys) as batch:
        for row in rows:
            item = {k: v for k, v in row.model_dump().items() if v is not None}
            batch.put_item(Item=item)
    return len(rows)


def seed(dynamodb: Any, fleet: Fleet, table_names: TableNames) -> dict[str, int]:
    """Write every technician, machine and ticket; return the row count per table."""
    return {
        "technicians": _write(dynamodb, table_names.technicians, "technicians", fleet.technicians),
        "machines": _write(dynamodb, table_names.machines, "machines", fleet.machines),
        "tickets": _write(dynamodb, table_names.tickets, "tickets", fleet.tickets),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the synthetic fleet into DynamoDB.")
    parser.add_argument("--table-prefix", default="", help="prefix for the table names")
    args = parser.parse_args(argv)

    names = TableNames.with_prefix(args.table_prefix)
    counts = seed(dynamodb_resource(), build_fleet(), names)
    print("Seeding the synthetic fleet (all data is synthetic)")
    print(f"Technicians: {counts['technicians']} rows (synthetic)")
    print(f"Machines: {counts['machines']} rows (synthetic)")
    print(f"Tickets: {counts['tickets']} rows (synthetic)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

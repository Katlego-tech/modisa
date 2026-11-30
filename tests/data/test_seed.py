"""The seed loader writes the synthetic fleet into the five tables, idempotently."""

from datetime import UTC, datetime
from typing import Any

from agent.store import KEYS, TableNames
from data.fleet import build_fleet
from data.seed import seed

NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)


def _items(dynamodb: Any, name: str) -> list[dict[str, Any]]:
    table = dynamodb.Table(name)
    response = table.scan()
    items = response["Items"]
    while "LastEvaluatedKey" in response:
        response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response["Items"])
    return items


def test_seed_writes_all_rows_to_moto(dynamodb: Any, table_names: TableNames):
    fleet = build_fleet(seed=1, now=NOW)
    seed(dynamodb, fleet, table_names)
    assert len(_items(dynamodb, table_names.technicians)) == len(fleet.technicians)
    assert len(_items(dynamodb, table_names.machines)) == len(fleet.machines)
    assert len(_items(dynamodb, table_names.tickets)) == len(fleet.tickets)
    for name in (table_names.technicians, table_names.machines, table_names.tickets):
        assert all(item["synthetic"] is True for item in _items(dynamodb, name))


def test_seed_is_idempotent(dynamodb: Any, table_names: TableNames):
    fleet = build_fleet(seed=1, now=NOW)
    seed(dynamodb, fleet, table_names)
    first = {key: _items(dynamodb, getattr(table_names, key)) for key in KEYS}
    seed(dynamodb, fleet, table_names)
    second = {key: _items(dynamodb, getattr(table_names, key)) for key in KEYS}
    for key, (pk, sk) in KEYS.items():
        assert len(second[key]) == len(first[key])
        keys = [(item[pk], item.get(sk) if sk else None) for item in second[key]]
        assert len(keys) == len(set(keys))
        assert sorted(map(repr, second[key])) == sorted(map(repr, first[key]))


def test_seed_leaves_pending_actions_and_audit_empty(dynamodb: Any, table_names: TableNames):
    seed(dynamodb, build_fleet(seed=1, now=NOW), table_names)
    assert _items(dynamodb, table_names.pending_actions) == []
    assert _items(dynamodb, table_names.audit_log) == []

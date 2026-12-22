"""Tests for app.core.ids."""

import uuid

from app.core.ids import new_id, parse_id
from app.core.ports import remap_port_refs


def test_ids_are_valid_unique_and_sorted_by_creation():
    ids = [new_id() for _ in range(5000)]
    assert len(set(ids)) == 5000
    assert ids == sorted(ids)
    parsed = uuid.UUID(ids[0])
    assert parsed.version == 7 and parsed.variant == uuid.RFC_4122


def test_parse_id():
    value = new_id()
    assert parse_id(value.upper()) == value
    for bad in (None, 1, "", "1", "../../etc", value + "/x"):
        assert parse_id(bad) is None


def test_remap_keeps_unknown_refs():
    old, new = new_id(), new_id()
    ports = {"a": f"{old}:out", "b": "5:out", "c": "5"}
    assert remap_port_refs(ports, {old: new}) == {"a": f"{new}:out", "b": "5:out", "c": "5"}
    assert remap_port_refs(ports, {"5": new}) == {"a": f"{old}:out", "b": f"{new}:out", "c": new}

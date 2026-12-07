"""MemorySqliteStore against nodus-memory 0.2.0's two store-facing changes.

* #6: ``recall`` counts a use of each node it returns through the store's optional
  ``record_usage(node_ids, user_id)`` hook. Without the hook the count lands on the returned
  objects only, so a persistent store kept 0 forever.
* #5: in a path glob, ``*`` stays within one segment and a whole-segment ``**`` matches zero or
  more. SQLite's ``GLOB`` lets ``*`` cross ``/``, so the store used to answer differently from
  ``InMemoryStore``. The parity cases are DERIVED by asking ``InMemoryStore`` the same question.

A real file-backed store (tmp_path), not ``:memory:``: the point of #6 is persistence.
"""
from __future__ import annotations

import pytest
from nodus_memory import InMemoryStore, MemoryNode, recall

from claw.memory.sqlite_store import MemorySqliteStore

USER = "u1"
PATHS = [
    "/memory/u1/claw/a",
    "/memory/u1/claw/a/deep",
    "/memory/u1/claw/a/deep/deeper",
    "/memory/u1/claw/b",
    "/memory/u1/other/x",
    "/memory/u1",
]
PATTERNS = [
    "/memory/u1/claw/*",
    "/memory/u1/claw/**",
    "/memory/u1/**",
    "/memory/u1/*/a",
    "/memory/u1/claw/a/*",
    "/memory/u2/**",
]


def _node(i: int, path: str | None = None) -> MemoryNode:
    return MemoryNode(content=f"note {i}", tags=["t"], user_id=USER, path=path)


@pytest.fixture
def sqlite_store(tmp_path):
    return MemorySqliteStore(tmp_path / "memory.db")


def test_recall_persists_usage_counts(sqlite_store, tmp_path):
    nodes = [sqlite_store.write(_node(i)) for i in range(3)]
    returned = recall("anything", USER, sqlite_store, tags=["t"], limit=2)
    assert len(returned) == 2, "control: recall must return something for usage to count"

    reopened = MemorySqliteStore(tmp_path / "memory.db")  # a fresh connection: persisted, not cached
    counts = {n.id: reopened.get(n.id, USER).usage_count for n in nodes}
    for node in returned:
        assert counts[node.id] == 1, counts
    untouched = [n.id for n in nodes if n.id not in {r.id for r in returned}]
    assert all(counts[i] == 0 for i in untouched), counts

    recall("anything", USER, sqlite_store, tags=["t"], limit=2)
    assert sum(reopened.get(n.id, USER).usage_count for n in nodes) == 4


def test_record_usage_is_scoped_to_the_user(sqlite_store):
    node = sqlite_store.write(_node(0))
    sqlite_store.record_usage([node.id], "someone-else")
    assert sqlite_store.get(node.id, USER).usage_count == 0
    sqlite_store.record_usage([node.id], USER)
    assert sqlite_store.get(node.id, USER).usage_count == 1


@pytest.mark.parametrize("pattern", PATTERNS)
def test_path_search_matches_in_memory_store(sqlite_store, pattern):
    mem = InMemoryStore()
    for i, path in enumerate(PATHS):
        sqlite_store.write(_node(i, path))
        mem.write(_node(i, path))
    expected = sorted(n.path for n in mem.search_by_path(pattern, USER, limit=100))
    got = sorted(n.path for n in sqlite_store.search_by_path(pattern, USER, limit=100))
    assert got == expected, (pattern, got, expected)


def test_a_single_star_no_longer_crosses_a_segment(sqlite_store):
    """The behaviour change itself, stated without the parity oracle."""
    for i, path in enumerate(PATHS):
        sqlite_store.write(_node(i, path))
    got = {n.path for n in sqlite_store.search_by_path("/memory/u1/claw/*", USER, limit=100)}
    assert got == {"/memory/u1/claw/a", "/memory/u1/claw/b"}


def test_path_search_still_respects_the_limit(sqlite_store):
    for i in range(5):
        sqlite_store.write(_node(i, f"/memory/u1/claw/n{i}"))
    assert len(sqlite_store.search_by_path("/memory/u1/claw/*", USER, limit=3)) == 3

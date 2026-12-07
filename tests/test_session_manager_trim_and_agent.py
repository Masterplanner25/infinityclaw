"""ClawSessionManager: transcript trimming, and agent attribution of Claw's string keys.

* ``prune_if_needed`` used to call ``SessionManager.prune(agent_id=<session key>)``, which deletes
  whole sessions breaking an age / per-agent policy and matched nothing, so a transcript was never
  trimmed. It now trims the stored transcript to ``max_messages`` with ``ContextPruner``.
* Claw's keys are strings, so nodus-session's ``list_by_agent`` reads ``provenance["agent_id"]``.
  Sessions created through Claw now carry it for ``agent:<id>:...`` keys.
"""
from __future__ import annotations

from claw.config.schema import SessionConfig
from claw.sessions.manager import ClawSessionManager

KEY = "agent:main:ch:telegram:peer:42"


def _mgr(max_messages: int = 6) -> ClawSessionManager:
    # compaction_threshold above max_messages so these tests exercise the trim alone
    return ClawSessionManager(SessionConfig(max_messages=max_messages, compaction_threshold=1000))


def _fill(m: ClawSessionManager, key: str, pairs: int) -> None:
    for i in range(pairs):
        m.append_user_message(key, f"u{i}")
        m.append_assistant_message(key, f"a{i}")


def test_prune_if_needed_trims_the_stored_transcript():
    m = _mgr(max_messages=6)
    _fill(m, KEY, 10)  # 20 messages
    assert len(m.get_messages(KEY)) == 20, "control: nothing trims on append"
    m.prune_if_needed(KEY)
    kept = m.get_messages(KEY)
    assert 0 < len(kept) <= 6, kept
    assert kept[-1] == {"role": "assistant", "content": "a9"}, "the most recent turn is kept"
    assert kept[0]["role"] == "user", "the trimmed transcript never starts mid-pair"


def test_prune_if_needed_leaves_a_short_transcript_alone():
    m = _mgr(max_messages=6)
    _fill(m, KEY, 2)
    m.prune_if_needed(KEY)
    assert len(m.get_messages(KEY)) == 4


def test_prune_if_needed_never_deletes_the_session():
    m = _mgr(max_messages=2)
    _fill(m, KEY, 5)
    m.prune_if_needed(KEY)
    assert m._store.load(KEY) is not None


def test_sessions_record_their_agent_and_list_by_agent_finds_them():
    m = _mgr()
    m.append_user_message(KEY, "hi")  # the first call creates the session
    m.append_user_message("agent:other:main", "hi")
    m.append_user_message("cron:job1:2026-12-07", "tick")
    found = {e.key for e in m._store.list_by_agent("main")}
    assert found == {KEY}, found
    assert {e.key for e in m._store.list_by_agent("other")} == {"agent:other:main"}


def test_explicit_provenance_wins_and_keys_without_an_agent_stay_unattributed():
    m = _mgr()
    entry = m.get_or_create("cron:job1", provenance={"agent_id": "main", "channel_id": "cron"})
    assert entry.provenance == {"agent_id": "main", "channel_id": "cron"}
    assert m.get_or_create("weave:a:b:c:d").provenance.get("agent_id") in (None, "")

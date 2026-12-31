"""[session.reset]: the daily reset, run by claw/programs/session_reset.nd."""
import asyncio
import datetime
import time

import pytest

from claw.config.schema import ClawConfig, ResetConfig, SessionConfig
from claw.sessions import daily_reset
from claw.sessions.daily_reset import DailyReset, next_reset
from claw.sessions.manager import ClawSessionManager


def _sessions(*keys: str) -> ClawSessionManager:
    manager = ClawSessionManager(SessionConfig())
    for key in keys:
        manager.append_user_message(key, "hello")
        manager.append_assistant_message(key, "hi")
    return manager


def test_next_reset_is_today_or_tomorrow_and_never_now():
    at = ResetConfig(hour=4, minute=30)
    day = datetime.datetime(2026, 12, 31)
    assert next_reset(day.replace(hour=4, minute=29), at) == day.replace(hour=4, minute=30)
    tomorrow = datetime.datetime(2027, 1, 1, 4, 30)
    assert next_reset(day.replace(hour=4, minute=30), at) == tomorrow
    assert next_reset(day.replace(hour=23), at) == tomorrow


@pytest.mark.parametrize("bad", [{"hour": 24}, {"hour": -1}, {"minute": 60}])
def test_a_time_that_does_not_exist_is_refused(bad):
    with pytest.raises(ValueError):
        ResetConfig(**bad)


async def test_every_session_with_history_is_cleared():
    keys = ["agent:main:a", "agent:main:b", "delegate:main:x:coder"]
    sessions = _sessions(*keys)
    sessions.get_or_create("agent:main:empty")
    report = await DailyReset(sessions, ResetConfig()).run_once()
    assert (report.cleared, report.busy, report.failed) == (3, [], [])
    assert all(sessions.get_messages(key) == [] for key in keys)
    # A cleared session still works, and an all-empty gateway is a normal run.
    assert (await DailyReset(sessions, ResetConfig()).run_once()).cleared == 0
    sessions.append_user_message(keys[0], "again")
    assert len(sessions.get_messages(keys[0])) == 1


async def test_a_turn_in_progress_finishes_first():
    sessions = _sessions("agent:main:a")
    lock = sessions.lock_for("agent:main:a")
    await lock.acquire()
    run = asyncio.create_task(DailyReset(sessions, ResetConfig()).run_once())
    await asyncio.sleep(0.5)
    assert len(sessions.get_messages("agent:main:a")) == 2
    sessions.append_assistant_message("agent:main:a", "the end of the turn")
    lock.release()
    assert (await run).cleared == 1
    assert sessions.get_messages("agent:main:a") == []


async def test_a_busy_or_failing_session_does_not_stop_the_others(monkeypatch):
    sessions = _sessions("agent:main:bad", "agent:main:busy", "agent:main:good")
    reset = sessions.reset

    def failing(key):
        if key == "agent:main:bad":
            raise OSError("store is broken")
        reset(key)

    monkeypatch.setattr(sessions, "reset", failing)
    async with sessions.lock_for("agent:main:busy"):
        report = await DailyReset(sessions, ResetConfig(), lock_wait_seconds=0.1).run_once()
    assert report.cleared == 1
    assert report.busy == ["agent:main:busy"]
    assert len(report.failed) == 1 and "store is broken" in report.failed[0]
    assert len(sessions.get_messages("agent:main:busy")) == 2
    assert not sessions.lock_for("agent:main:bad").locked()


async def test_a_program_that_fails_is_an_error(tmp_path, monkeypatch):
    broken = tmp_path / "broken.nd"
    broken.write_text("let x = missing_name\n", encoding="utf-8")
    monkeypatch.setattr(daily_reset, "PROGRAM", broken)
    with pytest.raises(RuntimeError, match="session_reset.nd"):
        await DailyReset(_sessions("agent:main:a"), ResetConfig()).run_once()


async def test_shutdown_does_not_wait_for_a_held_session():
    sessions = _sessions("agent:main:a")
    async with sessions.lock_for("agent:main:a"):
        run = asyncio.create_task(DailyReset(sessions, ResetConfig()).run_once())
        await asyncio.sleep(0.5)
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run
        started = time.monotonic()
        await asyncio.get_running_loop().shutdown_default_executor()
        assert time.monotonic() - started < 5
    assert len(sessions.get_messages("agent:main:a")) == 2


@pytest.mark.parametrize("enabled", [True, False])
async def test_the_gateway_schedules_it_when_enabled(enabled, tmp_path):
    from claw.gateway.server import ClawGateway

    config = ClawConfig.model_validate({
        "credentials": [{"id": "x", "api_key": "sk-test"}],
        "memory": {"db_path": ":memory:"},
        "session": {"reset": {"enabled": enabled}},
        "state_dir": str(tmp_path),
    })
    gateway = ClawGateway(config)
    await gateway.startup()
    try:
        assert ("daily-session-reset" in gateway._listener_tasks) is enabled
    finally:
        await gateway.shutdown()

"""Daily session reset: `[session.reset]`, carried out by a Nodus program.

`claw/programs/session_reset.nd` decides what is reset and carries on past a session that
fails. This module gives it a clock and three host functions, and nothing else: the runtime
is the default one, with no subprocess, network or environment access.

The program runs on a worker thread, because `NodusRuntime.run_source` blocks. Sessions and
their locks belong to the event loop, so each host function hands its work back to it.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import datetime
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

from nodus import NodusRuntime

from claw.config.schema import ResetConfig

from .manager import ClawSessionManager

logger = logging.getLogger(__name__)

PROGRAM = Path(__file__).resolve().parent.parent / "programs" / "session_reset.nd"

#: How long one session's reset waits for a turn in progress.
LOCK_WAIT_SECONDS = 60.0


@dataclass
class ResetReport:
    cleared: int = 0
    busy: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def next_reset(after: datetime.datetime, config: ResetConfig) -> datetime.datetime:
    """The first reset time strictly later than *after* (naive local time, as configured)."""
    target = after.replace(hour=config.hour, minute=config.minute, second=0, microsecond=0)
    return target if target > after else target + datetime.timedelta(days=1)


class DailyReset:
    def __init__(self, sessions: ClawSessionManager, config: ResetConfig,
                 *, lock_wait_seconds: float = LOCK_WAIT_SECONDS) -> None:
        self._sessions = sessions
        self._config = config
        self._lock_wait = lock_wait_seconds

    async def run_forever(self) -> None:
        after = datetime.datetime.now()
        while True:
            target = next_reset(after, self._config)
            logger.info("[session] next daily reset at %s local time", target.isoformat(" ", "minutes"))
            await asyncio.sleep(max(0.0, target.timestamp() - datetime.datetime.now().timestamp()))
            try:
                await self.run_once()
            except Exception as exc:
                logger.error("[session] daily reset failed: %s", exc)
            # A sleep can end a moment early; never schedule the same time twice.
            after = max(target, datetime.datetime.now())

    async def run_once(self) -> ResetReport:
        """Run the program once. Raises RuntimeError if the program itself fails."""
        loop = asyncio.get_running_loop()
        stop = threading.Event()
        try:
            report = await asyncio.to_thread(self._run_program, loop, stop)
        finally:
            stop.set()  # on shutdown, lets the worker thread go instead of waiting out a lock
        log = logger.warning if report.busy or report.failed else logger.info
        log("[session] daily reset: cleared=%d busy=%s failed=%s",
            report.cleared, report.busy, report.failed)
        return report

    def _run_program(self, loop: asyncio.AbstractEventLoop, stop: threading.Event) -> ResetReport:
        reports: list[ResetReport] = []

        def on_loop(coroutine):
            future = asyncio.run_coroutine_threadsafe(coroutine, loop)
            while True:
                try:
                    return future.result(timeout=0.25)
                except concurrent.futures.TimeoutError:
                    if future.done():
                        raise
                    if stop.is_set():
                        future.cancel()
                        raise RuntimeError("the gateway is shutting down") from None

        def report(cleared, busy, failed):
            reports.append(ResetReport(int(cleared), list(busy), list(failed)))

        runtime = NodusRuntime(max_steps=None)
        runtime.register_function(
            "sessions_with_history", lambda: on_loop(self._keys()), arity=0)
        runtime.register_function("reset_session", lambda key: on_loop(self._reset(key)), arity=1)
        runtime.register_function("report", report, arity=3)
        # The name is a label, not a path, so nothing is cached on disk.
        result = runtime.run_source(PROGRAM.read_text(encoding="utf-8"), filename="claw:session_reset")
        if not result["ok"]:
            raise RuntimeError(f"session_reset.nd: {result.get('error')}")
        if not reports:
            raise RuntimeError("session_reset.nd ended without a report")
        return reports[0]

    async def _keys(self) -> list[str]:
        return self._sessions.keys_with_history()

    async def _reset(self, key: str) -> str:
        lock = self._sessions.lock_for(key)
        try:
            await asyncio.wait_for(lock.acquire(), self._lock_wait)
        except asyncio.TimeoutError:
            return "busy"
        try:
            self._sessions.reset(key)
        except Exception as exc:  # answered, not raised: raising would end the program
            return f"{type(exc).__name__}: {exc}"
        finally:
            lock.release()
        return "cleared"

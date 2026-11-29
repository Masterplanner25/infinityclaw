"""Contention probe for the AINDY effect seam (runtime IDEM-13 / SUBSTRATE-WITNESS-1).

Fires K message keys x C concurrent sends of each key through the REAL seam (`execute_tool` ->
effect ledger -> adapter) and counts how many times the adapter actually sent each key.

    strict off: the runtime's default. Concurrent duplicates each deliver (C per key).
    strict on : one delivery per key, the other C-1 replay the first.

That is the presence signal for the strict-mode soak: a refused duplicate, produced on purpose,
because ordinary use rarely makes two sends of one message race. This replaces the one-off run of
2026-09-23 (5 keys x 5 concurrent -> 25 Telegram messages) with something anyone can rerun.

Needs a Postgres the runtime's schema is bootstrapped on, and a runtime user (same as
tests/test_effects_witness_live.py):

    AINDY_DATABASE_URL=postgresql://...  AINDY_CLAW_USER_ID=<users.id uuid>

Stub adapter (default; nothing leaves the process, each send takes --send-ms):

    python scripts/effects_contention_probe.py --strict both

Live channel (real messages -- 1 warm-up, then K*C with strict off and K with it on):

    python scripts/effects_contention_probe.py --strict both --live --config claw.toml \
        --channel telegram --peer <chat id>

★ --live connects the adapter, and a Telegram adapter starts a poller: STOP the gateway first
(Telegram allows one poller per bot token; a second gets 409 Conflict), and don't message the bot
during the run -- the probe's poller would consume it.

Exit status: 0 when every phase matched its expectation (off: >= 1 send per key; on: exactly 1),
1 otherwise.
"""
from __future__ import annotations

import argparse
import asyncio
import concurrent.futures
import os
import sys
import uuid
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_STRICT_ENV = "AINDY_TOOL_IDEMPOTENCY_STRICT"


class _StubAdapter:
    """Stands in for a channel: counts sends per message, takes a realistic amount of time."""

    channel_id = "probe"

    def __init__(self, send_ms: int) -> None:
        self._delay = send_ms / 1000.0
        self.sends: Counter[str] = Counter()

    async def send(self, channel_id: str, content: str, peer_id: str, **kwargs) -> str:
        await asyncio.sleep(self._delay)
        self.sends[content] += 1
        return f"stub-{uuid.uuid4().hex[:8]}"


class _CountingRegistry:
    """Wraps a real ChannelAdapterRegistry (or the stub) and counts what reached the adapter."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.sends: Counter[str] = Counter()

    async def send(self, channel_id: str, content: str, peer_id: str, **kwargs) -> str:
        receipt = await self._inner.send(channel_id, content, peer_id, **kwargs)
        self.sends[content] += 1
        return receipt


def _gate_counts() -> dict[str, float]:
    from AINDY.platform_layer.metrics import effect_gate_outcomes_total

    out: dict[str, float] = {}
    for metric in effect_gate_outcomes_total.collect():
        for sample in metric.samples:
            if sample.name.endswith("_total"):
                out[sample.labels.get("outcome", "?")] = sample.value
    return out


async def _phase(seam, registry: _CountingRegistry, *, strict: bool, keys: int, concurrency: int,
                 channel: str, peer: str) -> bool:
    os.environ[_STRICT_ENV] = "1" if strict else "0"  # the runtime reads it at call time
    run = uuid.uuid4().hex[:8]
    session = f"probe-{run}"
    before = _gate_counts()
    registry.sends.clear()

    jobs = []
    for k in range(keys):
        key = f"{session}:turn:{k}"
        content = f"[contention probe {run}] strict={'on' if strict else 'off'} key {k + 1}/{keys}"
        for _ in range(concurrency):
            jobs.append(seam.send(channel_id=channel, peer_id=peer, content=content,
                                  session_key=session, message_key=key))
    results = await asyncio.gather(*jobs, return_exceptions=True)

    after = _gate_counts()
    delta = {k: after.get(k, 0) - before.get(k, 0) for k in sorted(set(after) | set(before))}
    delta = {k: int(v) for k, v in delta.items() if v}
    errors = [r for r in results if isinstance(r, BaseException)]
    replays = sum(1 for r in results if isinstance(r, dict) and r.get("idempotent_replay"))
    per_key = sorted(registry.sends.values())

    ok = len(per_key) == keys and (all(n == 1 for n in per_key) if strict else all(n >= 1 for n in per_key))
    print(f"\n== strict {'ON ' if strict else 'OFF'} -- {keys} keys x {concurrency} concurrent = {len(jobs)} sends")
    print(f"   adapter sends      : {sum(per_key)} (per key: {per_key})")
    print(f"   replayed by ledger : {replays}")
    print(f"   errors             : {len(errors)}" + (f"  first: {errors[0]!r}" if errors else ""))
    print(f"   gate outcomes      : {delta or '(none)'}")
    print(f"   expectation        : {'exactly 1 per key' if strict else '>= 1 per key (the contract permits C)'}"
          f" -> {'MET' if ok and not errors else 'NOT MET'}")
    return ok and not errors


async def _main(args) -> int:
    db_url = os.environ.get("AINDY_DATABASE_URL", "")
    user_id = os.environ.get("AINDY_CLAW_USER_ID", "")
    if not (db_url.startswith("postgresql") and user_id):
        print("needs AINDY_DATABASE_URL (a bootstrapped Postgres) and AINDY_CLAW_USER_ID (a users.id)")
        return 2

    # every send must really be concurrent: asyncio.to_thread's default pool is cpu+4 threads
    workers = args.keys * args.concurrency + 8
    asyncio.get_running_loop().set_default_executor(concurrent.futures.ThreadPoolExecutor(max_workers=workers))

    from claw.aindy.effects import AINDYEffectSeam

    inner = None
    if args.live:
        from claw.channels.factory import build_extra_adapters
        from claw.channels.registry import ChannelAdapterRegistry
        from claw.config.loader import load_config

        cfg = load_config(Path(args.config))
        extra = {k: v for k, v in (cfg.channels.extra or {}).items() if k.lower() == args.channel.lower()}
        adapters = build_extra_adapters(extra)
        if not adapters:
            print(f"no usable [channels.extra.{args.channel}] in {args.config}")
            return 2
        inner = ChannelAdapterRegistry()
        inner.register(adapters[0])
        await inner.connect_all()
        channel, peer = adapters[0].channel_id, args.peer
    else:
        inner = _StubAdapter(args.send_ms)
        channel, peer = _StubAdapter.channel_id, "probe-peer"

    registry = _CountingRegistry(inner)
    # strict=True only so the seam sets the same lock wait the real config gets (90 s, past the send
    # timeout); each phase then sets the strict flag itself, and the runtime reads it per call.
    seam = AINDYEffectSeam(user_id=user_id, database_url=db_url, registry=registry, strict=True)
    seam.start(asyncio.get_running_loop())
    # ★ Warm up with ONE send first. The runtime loads its capability bundle on the first tool
    # call, in a subprocess, with no lock: N callers that all arrive cold spawn N interpreters
    # (~55 MB each; 25 at once was SIGKILLed past 1.5 GB). A live gateway warms on its first
    # message; the burst below must measure contention, not that cold start.
    warm = f"probe-warmup-{uuid.uuid4().hex[:8]}"
    await seam.send(channel_id=channel, peer_id=peer, content=f"[contention probe] warm-up {warm}",
                    session_key=warm, message_key=f"{warm}:0")
    registry.sends.clear()
    print(f"seam started: channel={channel} live={args.live} "
          f"strict wait={os.environ.get('AINDY_TOOL_IDEMPOTENCY_STRICT_WAIT_SECONDS', 'runtime default')}s")

    phases = {"off": [False], "on": [True], "both": [False, True]}[args.strict]
    ok = True
    try:
        for strict in phases:
            ok = await _phase(seam, registry, strict=strict, keys=args.keys, concurrency=args.concurrency,
                              channel=channel, peer=peer) and ok
    finally:
        if args.live:
            await inner.disconnect_all()
    print("\nRESULT:", "every phase met its expectation" if ok else "a phase did NOT meet its expectation")
    return 0 if ok else 1


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--strict", choices=("off", "on", "both"), default="both")
    p.add_argument("--keys", type=int, default=5)
    p.add_argument("--concurrency", type=int, default=5)
    p.add_argument("--send-ms", type=int, default=300, help="stub adapter send time (ignored with --live)")
    p.add_argument("--live", action="store_true", help="send through a real channel from --config")
    p.add_argument("--config", default=str(ROOT / "claw.toml"))
    p.add_argument("--channel", default="telegram")
    p.add_argument("--peer", default="", help="chat / peer id to deliver to (required with --live)")
    args = p.parse_args()
    if args.live and not args.peer:
        p.error("--live needs --peer")
    return asyncio.run(_main(args))


if __name__ == "__main__":
    raise SystemExit(main())

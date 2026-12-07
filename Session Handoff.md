Session Handoff — Infinity Claw — 2026-11-29 → 11-30

> This file holds the LAST session only. The previous one (Weave options B and C, 70f01b5) is in git history.

---

## Why Claw got attention this session

aindy-runtime's tool-path strict mode (runtime `IDEM-13`, `AINDY_TOOL_IDEMPOTENCY_STRICT`) cannot become
the runtime's default until a real consumer exercises it, and Claw is the only one: `claw.channel.send`
delivers real Telegram messages through the runtime's `execute_tool` seam, declared `EXACTLY_ONCE`.
The laptop has no memory to spare for it, so **Claw runs on the app server** next to A.I.N.D.Y.

## State at write time (2026-11-30 ~01:45Z)

```
master          c3f5b2f (#10: aindy-runtime floor >=2.43.0). 0 open PRs.
server          Hetzner box, `ssh aindy@<tailnet address>` (Windows OpenSSH; see runtime EXP-022).
                Container `claw-witness` running master c3f5b2f on runtime 2.43.0, strict=True, Telegram
                polling, ~253 MB of a 768 MB cap. Recreated 2026-11-30 01:35Z.
tests           server, runtime 2.43.0: 307 passed, 3 skipped (the Postgres witness tests run there).
soak window     2026-11-29 → ~2026-12-06. Ledger at the last recreate: 102 `success`, 1 `pending`
                (`332446d5`, 2026-11-29 17:52Z — a pool-starved probe of mine, NOT real traffic); gate
                counters empty. ★ Any `pending` row created after 2026-11-30 01:09Z is a finding.
```

## What shipped

| PR | What |
|---|---|
| #6 | **The suite ran itself.** `test_full_suite_regression` ran `pytest tests/` in a subprocess, which ran it again; on Windows the timeout killed only the venv launcher, so every run left orphaned full-suite interpreters (seven found, ~460 MB). It never failed because `check()` only records `[FAIL]`. `tests/conftest.py` now fails a test that recorded a FAIL; five subprocess reruns removed (413 s → 39 s); a stale fake fixed; three tests that call the real LLM and write `~/.claw` are `live_llm` (`CLAW_LIVE_LLM=1`). |
| #7 (→ #8) | aindy-runtime **2.42.0** (from 2.22.0); `[aindy] effects_strict` / `AINDY_EFFECTS_STRICT` (lock wait 90 s, past the 60 s send timeout — the runtime's 60 s default would expire with a slow send); `scripts/effects_contention_probe.py`; **build-backend fixed** (`setuptools.backends.legacy` does not exist — Claw had never installed from source); `nodus-auth` and `aiogram>=3.34` declared (both imported undeclared; aiogram 3.29 caps pydantic<2.14). #7 merged into its stacked base by mistake; #8 carried it to master. |
| #9 | Handoff; `test_register_claw_app_no_platform` restores `ANTHROPIC_API_KEY` (it left `sk-ant-test-fake` in `os.environ`, and `load_dotenv()` never overrides, so later `live_llm` tests got 401 — there was no stale key in the config). |
| #10 | aindy-runtime floor **2.43.0**: the three runtime fixes this soak found (below). |

## What the soak found in the runtime (all fixed in aindy-runtime 2.43.0)

| Finding | Seen from Claw | Fix |
|---|---|---|
| `IDEM-15`: a strict-lock waiter held a DB pool connection for its whole wait | 25 concurrent sends of 5 keys delivered 21 | waiters hold nothing between attempts (runtime #1017, DEC-140) |
| `CAPABILITY-PROVIDER-HERD-1`: each cold concurrent tool call spawned a worker interpreter (~55 MB) | 25-way burst OOM-killed the container | one worker per cold burst (runtime #1019) |
| `AUTH-SIGNAL-THREAD-1`: `auth_service` installed a SIGHUP handler at import | first import off the main thread failed, module half-imported | main thread only (runtime #1020) |

2.43.0 also makes the runtime's **syscall** strict lock the default (DEC-141). Claw's tool path is unchanged:
`[aindy] effects_strict` is still Claw's own switch, and it is on in `claw.server.toml`.

## Measured on the server

| run | strict OFF | strict ON, runtime 2.42.0 | strict ON, the 2.43.0 fix |
|---|---|---|---|
| live Telegram, 3 keys × 3 concurrent | 9 messages | **3** (6 replayed by the ledger) | — |
| stub, 9 / 10 / 16 concurrent | every send delivers | one per key | — |
| stub, 25 concurrent (5×5) | 25 | **21 — fails** (`IDEM-15`) | **5**, one per key |
| stub, 40 concurrent | — | — | still fails: Claw's own sessions exceed the pool |

The 40-way row is Claw's sizing, not the runtime's: Claw's seam opens one session per concurrent send
(through the real capability check), so 40 sends against the default pool of 10 + 20 fail before the lock
is reached, counted `degraded_gate_error`. Ordinary use never sends dozens of copies of one message at once,
so the soak is valid; size `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` if Claw ever fans out that wide.

## Server layout (all outside the app's clone; the app deploys with `up -d` only)

- `~/claw` — this repo. `~/claw-deploy/` — `Dockerfile` (versioned as `deploy/Dockerfile`;
  python:3.11-slim + gcc/libc6-dev/libpq-dev: the runtime pins psycopg2, no Linux wheel; upgrades
  pip + setuptools first, see docs/CI.md), `docker-compose.yml` (project `claw`, joins
  `aindy-apps-monolith_default`), `claw.server.toml` (no secrets), `setup.sh` (idempotent, arg = branch),
  `.env` (600), `run-suite.sh` (versioned as `deploy/run-suite.sh`). The two versioned files are
  copies: after a change merges, `cp ~/claw/deploy/{Dockerfile,run-suite.sh} ~/claw-deploy/` (compose
  builds from `../claw-deploy/Dockerfile`), then redeploy for a Dockerfile change.
- Database `claw_suite` (same role) is the test suite's scratch database, made by `run-suite.sh`.
- Database `claw_witness`, role `claw`, in the app's Postgres; runtime schema at Alembic 0022; witness
  user `c6800321-de7d-4bf1-abfd-544bebd117b6`. **Not in the app's nightly backup** — a soak database.

## Recipes

```bash
cd ~/claw-deploy
bash setup.sh master && docker compose up -d claw       # redeploy (setup.sh only builds; up -d recreates)
docker logs --since 10m claw-witness                     # health
docker exec claw-witness sh -c 'curl -s 127.0.0.1:18789/metrics/aindy | grep effect_gate'  # counters (reset on restart)
# ledger (durable):
docker exec -i aindy-apps-monolith-postgres-1 sh -c 'psql -U "$POSTGRES_USER" -d claw_witness -Atc "select status,count(*) from effect_records group by status"'
# test a branch WITHOUT touching the running gateway OR the soak ledger:
bash setup.sh <branch> && bash run-suite.sh
#   runs the suite against its own database (claw_suite) and fails unless the Postgres witness
#   tests wrote there and claw_witness's row count is unchanged. Never `docker compose run … pytest`
#   directly: it inherits .env, and the witness tests write 2 stub rows into claw_witness per run.
# presence probe: STOP the gateway first (one Telegram poller per bot), then
docker compose stop claw && docker compose run --rm --no-deps -T claw python scripts/effects_contention_probe.py \
  --strict both --keys 3 --concurrency 3 --live --config /deploy/claw.server.toml --channel telegram --peer <chat id>
docker compose up -d claw
```

**Read the counters and the ledger before every recreate** — the counter resets.
**Ship scripts to the server as files** (`scp`, then `bash file < /dev/null`): `docker compose run` inside
`ssh … 'bash -s' < script` reads the rest of the script from stdin and silently drops it.

## What's next

1. Use Claw on Telegram normally through ~2026-12-06.
2. At the end, read the ledger and counters: no `pending` row created after 2026-11-30 01:09Z, `success`
   growing, no `degraded*` in the gate counter. That readout goes to aindy-runtime, where the IDEM-13 flip
   is its own decision (DEC-142).
3. After the flip ships in a runtime release, raise this repo's floor to it. `[aindy] effects_strict` can then
   stay as an explicit opt-out rather than the only way strict is on.

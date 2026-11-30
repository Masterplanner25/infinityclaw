Session Handoff — Infinity Claw — 2026-11-29 (updated 2026-11-30)

> This file holds the LAST session only. The previous one (Weave options B and C, 70f01b5) is in git history.

---

## Why Claw got attention this session

aindy-runtime's tool-path strict mode (runtime `IDEM-13`, `AINDY_TOOL_IDEMPOTENCY_STRICT`) cannot become
the runtime's default until a real consumer exercises it, and Claw is the only one: `claw.channel.send`
delivers real Telegram messages through the runtime's `execute_tool` seam, declared `EXACTLY_ONCE`.
The laptop has no memory to spare for it, so **Claw now runs on the app server** next to A.I.N.D.Y.

## State at write time

```
master          8887441 (#6). ★ #7 MERGED INTO ITS STACKED BASE (fix/tests-recursion-and-silent-check),
                NOT master: #8 carries it onto master and is OPEN. Until #8 merges, master has no
                effects_strict, no runtime 2.42.0 floor, no probe, and is not pip-installable.
server          Hetzner box, `ssh aindy@<tailnet address>` (Windows OpenSSH; see runtime EXP-022).
                Container `claw-witness` running 9af2a82 (#7's merge commit), strict=True, Telegram polling,
                ~253 MB of a 768 MB cap. Redeployed 2026-11-29 17:22Z.
tests           laptop master 301 passed, 5 skipped; with #7: 305 passed. Server (clean install): 307 passed
                (the 2 Postgres witness tests run there).
soak window     2026-11-29 → ~12-06. Baseline before the 17:22Z recreate: 78 `success` effect rows, 0 other,
                gate counters empty.
```

## ★ Update 2026-11-30 01:09Z — runtime 2.43.0

aindy-runtime **2.43.0** is released (IDEM-15 pool fix, provider single-flight, SIGHUP fix; syscall strict lock
default ON). This PR (#10) raises the floor to it. The server runs **#10's branch** (`4cc70b1`, runtime 2.43.0,
strict=True, ~253 MB); switch to `master` after it merges (`bash setup.sh master && docker compose up -d claw`).
Server suite on 2.43.0: 307 passed, 3 skipped.

**Soak baseline at this recreate:** 102 `success`, 1 `pending` (`332446d5`, 2026-11-29 17:52Z — a pool-starved
probe, not real traffic), gate counters empty. **Any `pending` row created after 01:09Z on 2026-11-30 is a finding.**
The 25-way probe that failed on 2.42.0 (21 sends for 5 keys) has not been re-run on 2.43.0 here; the runtime measured
it at one per key.

## What shipped

| PR | What |
|---|---|
| #6 | **The suite ran itself.** `test_full_suite_regression` ran `pytest tests/` in a subprocess, which ran it again; on Windows the timeout killed only the venv launcher, so every run left orphaned full-suite interpreters (seven found, ~460 MB). It never failed because `check()` only records `[FAIL]`. `tests/conftest.py` now fails a test that recorded a FAIL; five subprocess reruns removed (413 s → 39 s); a stale fake fixed; three tests that call the real LLM and write `~/.claw` are `live_llm` (`CLAW_LIVE_LLM=1`). |
| #7 (→ #8) | aindy-runtime **2.42.0** (from 2.22.0); `[aindy] effects_strict` / `AINDY_EFFECTS_STRICT` (lock wait 90 s, past the 60 s send timeout — the runtime's 60 s default would expire with a slow send); `scripts/effects_contention_probe.py`; **build-backend fixed** (`setuptools.backends.legacy` does not exist — Claw had never installed from source); `nodus-auth` and `aiogram>=3.34` declared (both imported undeclared; aiogram 3.29 caps pydantic<2.14). |
| this PR | This handoff; `test_register_claw_app_no_platform` restores `ANTHROPIC_API_KEY` (it left `sk-ant-test-fake` in `os.environ`, and `load_dotenv()` never overrides, so later `live_llm` tests got 401). |

## Measured on the server

| run | strict OFF | strict ON |
|---|---|---|
| live Telegram, 3 keys × 3 concurrent | 9 messages | **3** (6 replayed by the ledger) |
| stub, 9 / 10 / 16 concurrent | every send delivers | one per key |
| stub, 25 concurrent (5×5) | 25 | **21 — fails** (runtime `IDEM-15`: the lock shares the DB pool) |

Ordinary use never sends 16 copies of one message at once, so the soak is valid; the 25-way failure is
the runtime's to fix before its default moves.

## Server layout (all outside the app's clone; the app deploys with `up -d` only)

- `~/claw` — this repo. `~/claw-deploy/` — `Dockerfile` (python:3.11-slim + gcc/libc6-dev/libpq-dev:
  the runtime pins psycopg2, no Linux wheel), `docker-compose.yml` (project `claw`, joins
  `aindy-apps-monolith_default`), `claw.server.toml` (no secrets), `setup.sh` (idempotent), `.env` (600).
- Database `claw_witness`, role `claw`, in the app's Postgres; runtime schema at Alembic 0022; witness
  user `c6800321-de7d-4bf1-abfd-544bebd117b6`. **Not in the app's nightly backup** — a soak database.

## Recipes

```bash
cd ~/claw-deploy
bash setup.sh master && docker compose up -d claw       # redeploy (after #8 merges: master)
docker logs --since 10m claw-witness                     # health
docker exec claw-witness sh -c 'curl -s 127.0.0.1:18789/metrics/aindy | grep effect_gate'  # counters (reset on restart)
# ledger (durable):
docker exec -i aindy-apps-monolith-postgres-1 sh -c 'psql -U "$POSTGRES_USER" -d claw_witness -Atc "select status,count(*) from effect_records group by status"'
# presence probe: STOP the gateway first (one Telegram poller per bot), then
docker compose stop claw && docker compose run --rm --no-deps -T claw python scripts/effects_contention_probe.py \
  --strict both --keys 3 --concurrency 3 --live --config /deploy/claw.server.toml --channel telegram --peer <chat id>
docker compose up -d claw
```

**Read the counters and the ledger before every recreate** — the counter resets.

## What's next

1. Merge **#8**, then redeploy from `master`.
2. Use Claw on Telegram normally through ~12-06. At the end: no `pending` rows, `success` growing, no
   `degraded*` in the gate counter.
3. The runtime side (IDEM-15 fix, syscall-path measurement) is tracked in aindy-runtime `TECH_DEBT.md`.

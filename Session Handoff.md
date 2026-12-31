# Session Handoff — Infinity Claw — 2026-12-30

> This file holds the last session only. Earlier ones are in git history.

## State

- **Claw is live** on the app server: container `claw-witness`, Telegram polling. It went to
  aindy-runtime 2.49.1 on 2026-12-29 05:01Z (#22), per the aindy-runtime handoff. This session did
  not connect to the server, so nothing about it was re-checked.
- **The November soak is over.** It was the evidence for the runtime turning tool-path strict mode on
  by default (DEC-148, aindy-runtime 2.44.0). `[aindy] effects_strict` still sets it explicitly.

## This session (docs, license, placeholders: #23)

- MIT `LICENSE`, declared in `pyproject.toml`. That needs setuptools 77.0.3 or later to build.
- README checked against a clean install (WebChat only, throwaway home, placeholder key) and corrected.
  `check`, `doctor`, `agents list`, `cron list`, `status`, `/health`, `/ready` and WebChat's page all
  worked. No turn was run against the real LLM, and no channel but WebChat was started.
- **The four `workflows/*.nd` files had never parsed**, and nothing in Claw ran them. They became valid
  placeholders; the second PR replaced `session_reset.nd` with a real program.
- `docs/DEPLOYMENT.md` offered `pip install infinityclaw`. No such package exists.

## Second PR (2026-12-31): the daily session reset, in Nodus

- `[session.reset]` was documented and on by default, but nothing read it and nothing called `reset()`.
  `claw/programs/session_reset.nd` now does it, run by `claw/sessions/daily_reset.py`.
- **It changes the live bot at the next deploy**: every conversation's history is cleared at 04:00
  container time, which is UTC. To choose, set `[session.reset]` in `claw.server.toml` before deploying.
- After deploying, look for `next daily reset at` in the log at startup, and `daily reset: cleared=`
  after the first one.

**Merging does not deploy.**

## Open

- **Eleven declared `nodus-*` packages are never imported by name**: agent, circuit-breaker, delivery,
  events, extensions, gateway, governance, mcp, protocol, retry, router. Some may be needed by others
  that are. Not removed, because this is what the live image installs.
- `docs/DECISIONS.md` and the `OPENCLAW_*` plans still describe the original Nodus design. They are
  records of that time, not of the code.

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

# Infinity Claw

**The first company application built on infrastructure Masterplan Infinite Weave itself created.**

Infinity Claw is a personal AI assistant that runs live on a server, with Telegram as its channel. It is the first application built on the Infinity Algorithm's substrate. Its AINDY integration is the HTTP bridge (turn lifecycle events, optional MAS memory backend) and, with `[aindy] effects_backend = "aindy"`, outbound message delivery routed through the runtime's tool seam (`execute_tool`, `EXACTLY_ONCE` per message — a retried message is refused by the runtime's effect ledger). The runtime tracks that slice as `SUBSTRATE-WITNESS-1`; other effects still bypass it.

---

## What this demonstrates

| Layer | Technology |
|---|---|
| Nodus packages | Session, memory, channel, LLM, auth and observability libraries from the [Nodus ecosystem](https://github.com/Masterplanner25/Nodus). The daily session reset is a Nodus program (see [Nodus programs](#nodus-programs)); the rest of Claw is Python |
| Execution kernel | [aindy-runtime](https://github.com/Masterplanner25/aindy-runtime), optional: turn events, MAS memory, and a tool seam that refuses to send the same message twice. The version floor is in `pyproject.toml` |
| Gateway | FastAPI + WebSocket + REST control plane |
| Channels | WebChat (built-in), Discord, Telegram, Slack, Matrix, Signal |
| Memory | SQLite-backed memory with per-agent recall injection |
| Sessions | Per-peer DM scoping, LLM-based compaction, message pruning |
| Scheduling | APScheduler cron jobs with configurable delivery |
| Auth | JWT issuance + persistent API key store |
| Skills | File-based skill system with allow/deny gating |
| Observability | Structured logs, and OTel tracing via `nodus-observability-framework` once its `[otel]` extra is installed; AINDY turn lifecycle events |

---

## Quick start

**Requirements:** Python 3.11+, an Anthropic API key.

```bash
git clone https://github.com/Masterplanner25/infinityclaw.git
cd infinityclaw

python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # macOS / Linux

pip install -e .

cp .env.example .env
# edit .env — set ANTHROPIC_API_KEY

claw check               # validates the config
claw doctor              # checks each subsystem; makes one live API call

claw start
# Gateway:  http://127.0.0.1:18789/
# WebChat:  http://127.0.0.1:18789/
# WebSocket ws://127.0.0.1:18789/ws/chat
# Health    http://127.0.0.1:18789/health
```

---

## Configuration

All configuration lives in `claw.toml`. The minimal setup:

```toml
[[agents.list]]
id = "main"
name = "Claw"
default = true
```

Environment variables override file values:

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Primary LLM credential |
| `CLAW_GATEWAY_TOKEN` | Bearer token for gateway auth (omit to disable) |
| `AINDY_API_KEY` | AINDY platform key (enables kernel bridge) |
| `AINDY_URL` | AINDY runtime URL (default: `http://localhost:8000`) |

### AINDY integration

Install the extra with `pip install -e ".[aindy]"`, set `[aindy] enabled = true` in `claw.toml` and provide `AINDY_API_KEY` to enable the AINDY bridge. When enabled, Infinity Claw emits turn lifecycle events (`sys.v1.claw.turn.start`, `sys.v1.claw.turn.complete`, `sys.v1.claw.turn.error`) as fire-and-forget syscalls. AINDY being unreachable never blocks a turn.

### Channel adapters

WebChat needs nothing extra. Each other adapter needs its client library:

| Channel | Install |
|---|---|
| Telegram | `pip install -e ".[telegram]"` |
| Discord | `pip install discord.py` |
| Slack | `pip install slack-bolt aiohttp` |
| Matrix | `pip install matrix-nio` |
| Signal | see `docs/CHANNELS.md` |

Telegram is the one in live use. A Telegram bot allows one poller at a time, so do not start
a second gateway with the token of a running one.

Then uncomment and fill in the relevant section of `claw.toml`:

```toml
[channels.extra.telegram]
token = "BOT_TOKEN"

[channels.extra.discord]
token = "BOT_TOKEN"

[channels.extra.slack]
bot_token = "xoxb-..."
app_token  = "xapp-..."
```

---

## CLI

```bash
claw start              # start the gateway
claw start --daemon     # background process (POSIX)
claw stop               # send SIGTERM to daemon
claw status             # check if daemon is running
claw check              # validate config and exit
claw doctor             # health-check all subsystems
claw agents list        # list configured agents
claw cron list          # list cron jobs
claw workspace list     # workspace objects (needs [workspace] enabled = true)
claw weave status       # peer nodes (needs [weave] enabled = true)
claw backup             # archive all data stores
claw restore            # restore them from an archive
```

---

## Nodus programs

`claw/programs/session_reset.nd` is the daily session reset. At `[session.reset]`'s time (04:00 local,
on by default) the gateway runs it in an embedded Nodus runtime with no network, subprocess or
environment access. It clears each conversation's history, lets a turn in progress finish first, and
reports any session it could not clear. Long-term memory is kept.

`workflows/` holds three more `.nd` files: `boot`, `bootstrap` and `heartbeat`. **They are
placeholders.** Each prints one line, and nothing in the gateway runs them. Run one with:

```bash
nodus run workflows/boot.nd
```

---

## Project structure

```
claw/               # core package
  agents/           # agent registry, prompt builder, streaming turn
  aindy/            # async bridge to AINDY SDK
  auth/             # JWT + API key store
  channels/         # adapter registry, pairing, DM policy
  config/           # schema (Pydantic) + TOML/JSON loader
  coordination/     # agent-to-agent delegation (optional)
  cron/             # APScheduler cron manager
  gateway/          # FastAPI app, WebSocket handlers, auth middleware
  knowledge/        # workspace file index, SQLite FTS5 (optional)
  memory/           # MemoryManager, SQLite store, recall injection
  programs/         # Nodus programs the gateway runs
  permissions/      # per-agent capability enforcement
  routing/          # binding resolver, inbound envelope
  sessions/         # session manager, compactor, pruner, key builder
  skills/           # loader, injector, allow/deny gate
  tools/            # tool registry, standard tools (browser_fetch, etc.)
  weave/            # peer-node registry and client (optional)
  workspace/        # bootstrapper, initializer, workspace objects
claw_discord/       # Discord channel adapter
claw_matrix/        # Matrix channel adapter
claw_signal/        # Signal channel adapter
claw_slack/         # Slack channel adapter
claw_telegram/      # Telegram channel adapter
claw_webchat/       # Built-in browser chat UI + WebSocket adapter
deploy/             # server Dockerfile and suite runner
workflows/          # Nodus placeholders
tests/              # test suite
```

---

## Development

```bash
pip install -e ".[aindy,telegram]" "pytest>=8" "pytest-asyncio>=0.23"
pytest tests/ -q
```

The tests drive the real FastAPI app, with stand-ins for the LLM and the channels. Three tests call
the real LLM and are skipped unless `CLAW_LIVE_LLM=1`; two more need a Postgres. `master` is
protected, and `docs/CI.md` says what each required check proves.

---

## Masterplan Infinite Weave

Infinity Claw is the first concrete application in the **Masterplan Infinite Weave** — a framework for building interconnected agentic systems on the Nodus runtime. The Nodus Language Ecosystem provides the orchestration layer; AINDY provides the execution kernel, memory substrate, and event bus that agents share across the weave.

More agents, integrations, and documentation will follow.

## License

MIT. See [LICENSE](LICENSE).

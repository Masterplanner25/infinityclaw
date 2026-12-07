# CI and merging — Infinity Claw

`master` is protected. Nothing reaches it except through a pull request whose **four required checks
pass on a branch that is up to date with `master`**. The rule applies to admins too. This page is the
record of what each check proves, how to reproduce it locally, and the rules for changing the set.

The workflow is `.github/workflows/ci.yml` (workflow name **Claw CI**). It runs on every pull request
to `master`, on every push to `master`, weekly (Monday 08:00 UTC), and by hand (`workflow_dispatch`).

---

## The required checks

| Check (job `name:`) | What it proves | Reproduce locally |
|---|---|---|
| **Lint** | No syntax errors, invalid comparisons or undefined names (ruff `E9,F63,F7,F82`, ruff pinned). | `ruff check --select E9,F63,F7,F82 claw claw_webchat claw_telegram claw_discord claw_slack claw_matrix claw_signal tests scripts` |
| **Tests (PostgreSQL)** | The full suite passes on Python 3.11 with the server's extras (`.[aindy,telegram]`), against a `pgvector/pgvector:pg16` database with the runtime schema bootstrapped — and the two Postgres witness tests (`tests/test_effects_witness_live.py`) **actually wrote to the effect ledger**. | `venv\Scripts\python.exe -m pytest tests/ -q` (the witness tests skip without a Postgres; see below) |
| **Package Build** | The sdist and wheel build and pass `twine check`; the wheel installs into a fresh venv **outside the checkout**, `claw --help` runs, and the gateway module imports. | `python -m build && python -m twine check dist/*` |
| **pip-audit (OSV)** | No installed dependency (with the server's extras) has a known advisory. Claw itself is installed editable and skipped: `claw` on PyPI is a different project. | `pip install -e ".[aindy,telegram]" pip-audit && pip-audit --skip-editable` |

### Why each check is shaped the way it is

- **Tests need no real credential.** The config loader refuses to start without an LLM credential, so CI
  sets a placeholder `ANTHROPIC_API_KEY`. Only `live_llm` tests call the provider, and they run only with
  `CLAW_LIVE_LLM=1`; in CI they skip. The run's `-rs` output lists every skip with its reason.
- **The witness tests run in CI, and CI checks they ran.** They skip unless `AINDY_DATABASE_URL` and
  `AINDY_CLAW_USER_ID` are set, and a skip is silent in a `-q` run. CI bootstraps the schema, creates a
  user, and **fails if `effect_records` did not grow** during the run. "No skip line" is not proof: a
  deselected or renamed test prints nothing either.
- **Lint gates the crash class only.** The default ruff rule set reports about 80 more findings on the
  current tree, mostly unused imports. Widening the selection is a cleanup PR of its own (fix the tree,
  then widen), never a switch flipped on red.
- **pip-audit asks about the outside world.** It can turn red on an unchanged `master` when a new advisory
  is published; the weekly run exists so that is noticed without a PR. Before citing it as evidence, check
  when it last ran. To accept a finding, add `--ignore-vuln <ID>` in `ci.yml` with a dated reason in the
  comment beside it.
- **The audit upgrades `pip` and `setuptools` before installing.** The runner's Python bundles
  setuptools 79.0.1, which carries two build-time advisories (GHSA-h35f-9h28-mq5c, GHSA-xmj3-9gf7-h52w).
  Nothing in Claw's dependency tree requires setuptools, so auditing the bundled copy would report the
  runner, not the project. The server image, `python:3.11-slim`, bundles the same 79.0.1; `deploy/Dockerfile` upgrades it the
  same way (deployed 2026-12-07; the image now carries setuptools 84.2.1).

---

## Branch protection on `master`

| Setting | Value |
|---|---|
| Required status checks | `Lint`, `Tests (PostgreSQL)`, `Package Build`, `pip-audit (OSV)` |
| Require branches to be up to date (`strict`) | on — rebase or merge `master` into the PR when it moves |
| Enforce for administrators | on |
| Force pushes / branch deletion | off |
| Required reviews | none (single-maintainer repo; the checks are the gate) |
| Delete head branches after merge | on (repository setting) |

Direct pushes to `master` are refused: a push cannot carry the required checks, which only report on a
pull request's head.

### Rules for changing the checks

1. **A required check must report on every pull request.** No `paths:` filter on the workflow and no
   job-level `if:`. A filtered required check never reports on an unrelated PR, and that PR can then never
   merge.
2. **A check's name is its identity.** The required contexts are the jobs' `name:` values. Renaming a job
   means changing the protection rule in the same PR, or every PR blocks on a check that no longer exists.
3. **Adding a required check:** land the job first (it reports on its own PR), confirm it is green on
   `master`, then add its name to the protection rule.
4. **Do not make a check pass by narrowing what it runs.** If a test cannot run in CI, say why in this file
   and in the workflow, and keep a liveness assertion that the rest still ran.

---

## Testing on the server

The deployment on the app server has its own runner, `deploy/run-suite.sh` (copied to
`~/claw-deploy/run-suite.sh`). It runs the suite in the deployed image against a scratch database,
`claw_suite`, and fails unless the witness tests wrote there **and** the live soak ledger (`claw_witness`)
is unchanged. Never run `docker compose run … pytest` there directly: it inherits the deployment's `.env`
and writes test rows into the live ledger.

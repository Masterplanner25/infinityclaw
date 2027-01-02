#!/bin/bash
# Run Claw's full test suite in the deployed image WITHOUT touching the soak ledger.
#
# Why: `docker compose run claw pytest` inherits .env, so DATABASE_URL / AINDY_DATABASE_URL point at
# claw_witness, and the two Postgres witness tests (tests/test_effects_witness_live.py) wrote two
# stub `claw.channel.send` rows into the live ledger on every run (found 2026-12-07: 11-30 00:53,
# 12-07 05:06 and 06:10). The live gate counter never saw them (separate container), so the ledger
# and the counter disagreed for a reason that had nothing to do with the gate.
#
# Now: the suite gets its own database, claw_suite (same `claw` role, bootstrapped like
# claw_witness, its own user row), and two checks make the result trustworthy:
#   1. the witness tests RAN against it: rows land in claw_suite's ledger (not just "no skip");
#   2. claw_witness's effect_records count is unchanged by the run.
# Usage (on the server): bash ~/claw-deploy/run-suite.sh   (after setup.sh has built the image)
# This file is the versioned copy; the server runs it from ~/claw-deploy/, next to setup.sh,
# docker-compose.yml and .env, which it needs. After changing it here, scp it there.
set -uo pipefail
cd ~/claw-deploy
PG=aindy-apps-monolith-postgres-1
PW=$(grep '^CLAW_PG_PASSWORD=' .env | cut -d= -f2-)
SUITE_DB=claw_suite
SUITE_URL="postgresql://claw:${PW}@postgres:5432/${SUITE_DB}"
psql_app() { docker exec -i "$PG" sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atq'; }
witness_count() {
  docker exec -i "$PG" sh -c 'psql -U "$POSTGRES_USER" -d claw_witness -Atc "select count(*) from effect_records"'
}
suite_count() {
  docker exec -i "$PG" sh -c "psql -U \"\$POSTGRES_USER\" -d ${SUITE_DB} -Atc 'select count(*) from effect_records'"
}
run_claw() { docker compose run --rm --no-deps -T \
  -e DATABASE_URL="$SUITE_URL" -e AINDY_DATABASE_URL="$SUITE_URL" "$@"; }

echo "== scratch database ($SUITE_DB)"
if [ -z "$(echo "SELECT 1 FROM pg_database WHERE datname='${SUITE_DB}'" | psql_app)" ]; then
  echo "CREATE DATABASE ${SUITE_DB} OWNER claw" | psql_app
fi
docker exec -i "$PG" sh -c "psql -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d ${SUITE_DB} -Atq -c 'CREATE EXTENSION IF NOT EXISTS vector'"
# --reconcile: this database outlives the image, so a release that adds columns (2.50.0 did) exits 3
# without it. Additive only, and only ever claw_suite. A failure stops here: piped into `tail`, it
# was hidden, and the suite would have run on the old schema.
if ! OUT=$(run_claw claw aindy-runtime bootstrap-schema --reconcile 2>&1); then
  echo "$OUT" | tail -20; echo "FAIL: could not bring ${SUITE_DB} to the image's schema"; exit 1
fi
echo "$OUT" | tail -2

echo "== suite user"
OUT=$(run_claw claw python - 2>&1 <<'PY'
import secrets, uuid
from AINDY.db.database import SessionLocal
from AINDY.db.models.user import User
db = SessionLocal()
u = db.query(User).filter(User.email == "claw-suite@witness.local").first()
if u is None:
    u = User(id=uuid.uuid4(), email="claw-suite@witness.local", hashed_password="!" + secrets.token_hex(16))
    db.add(u)
    db.commit()
    db.refresh(u)
print("SUITE_USER_ID=" + str(u.id))
db.close()
PY
)
SUITE_UID=$(echo "$OUT" | grep '^SUITE_USER_ID=' | tail -1 | cut -d= -f2)
python3 -c "import uuid,sys; uuid.UUID(sys.argv[1])" "$SUITE_UID" 2>/dev/null || { echo "$OUT" | tail -20; exit 1; }
echo "$SUITE_UID"

echo "== suite"
BEFORE=$(witness_count)
SUITE_BEFORE=$(suite_count)
LOG=$(mktemp)
run_claw -e AINDY_CLAW_USER_ID="$SUITE_UID" -e PYTHONDONTWRITEBYTECODE=1 \
  claw python -m pytest tests -q -p no:cacheprovider -rs 2>&1 | tee "$LOG" | tail -3
RC=${PIPESTATUS[0]}
AFTER=$(witness_count)
SUITE_AFTER=$(suite_count)

echo "== checks"
FAIL=0
# Liveness: "no skip message" is not proof (a deselected test prints none); rows landing in the
# scratch ledger are.
if grep -q "the witness needs AINDY_DATABASE_URL" "$LOG" || [ "$SUITE_AFTER" -le "$SUITE_BEFORE" ]; then
  echo "FAIL: the Postgres witness tests did not write to ${SUITE_DB} ($SUITE_BEFORE -> $SUITE_AFTER), so the Postgres path went untested"; FAIL=1
else
  echo "ok: the Postgres witness tests ran against ${SUITE_DB} ($SUITE_BEFORE -> $SUITE_AFTER rows)"
fi
if [ "$BEFORE" = "$AFTER" ]; then
  echo "ok: claw_witness effect_records unchanged ($BEFORE)"
else
  echo "FAIL: claw_witness effect_records changed $BEFORE -> $AFTER during the suite"; FAIL=1
fi
rm -f "$LOG"
[ "$RC" -eq 0 ] && [ "$FAIL" -eq 0 ]

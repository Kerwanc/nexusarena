#!/bin/bash
# Loads sql/01..05 (schema, triggers, views, procedures, seed) on first start.
set -euo pipefail
for f in /sql/01_schema.sql /sql/02_constraints_triggers.sql /sql/03_views.sql \
         /sql/04_procedures.sql /sql/05_seed.sql; do
  echo "[nexusarena] loading $f"
  mariadb -uroot -p"${MARIADB_ROOT_PASSWORD}" < "$f"
done

#!/bin/bash
# Runs once, on first start of the MariaDB container.
# Gives the application user rights on the main DB and on the throwaway test DB.
set -euo pipefail
mariadb -uroot -p"${MARIADB_ROOT_PASSWORD}" <<SQL
GRANT ALL PRIVILEGES ON \`${MARIADB_DATABASE}\`.* TO '${MARIADB_USER}'@'%';
GRANT ALL PRIVILEGES ON \`${TEST_DB_NAME:-nexusarena_test}\`.* TO '${MARIADB_USER}'@'%';
FLUSH PRIVILEGES;
SQL

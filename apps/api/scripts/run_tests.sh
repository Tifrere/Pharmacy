#!/bin/sh
# Lance les tests sur la base neurynex_test (les tests vident les tables : ne jamais viser la base de dev).
set -e
TEST_URL="${TEST_DATABASE_URL:-postgresql+psycopg://neurynex:neurynex_dev@db:5432/neurynex_test}"
DATABASE_URL="$TEST_URL" alembic upgrade head
TEST_DATABASE_URL="$TEST_URL" DATABASE_URL="$TEST_URL" pytest -q "$@"

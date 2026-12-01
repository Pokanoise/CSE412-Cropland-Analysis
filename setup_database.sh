#!/usr/bin/env bash
set -e

SUPER="${SUPERUSER:-postgres}"
HOST="${PGHOST:-localhost}"
PORT="${PGPORT:-5432}"

echo "Creating roles and database on $HOST:$PORT"

psql -h "$HOST" -p "$PORT" -U "$SUPER" -v ON_ERROR_STOP=1 <<'SQL'
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cropland') THEN
    CREATE ROLE cropland LOGIN PASSWORD 'cropland';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cropland_ro') THEN
    CREATE ROLE cropland_ro LOGIN PASSWORD 'readonly';
  END IF;
END
$$;
SQL

if ! psql -h "$HOST" -p "$PORT" -U "$SUPER" -lqt | cut -d '|' -f 1 | grep -qw cropland; then
  psql -h "$HOST" -p "$PORT" -U "$SUPER" -c "CREATE DATABASE cropland OWNER cropland;"
fi

psql -h "$HOST" -p "$PORT" -U "$SUPER" -d cropland -c "CREATE EXTENSION IF NOT EXISTS postgis;"
psql -h "$HOST" -p "$PORT" -U "$SUPER" -d cropland -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"

echo "Loading schema and data from the dump"
psql -h "$HOST" -p "$PORT" -U "$SUPER" -d cropland -f sql/cropland_dump.sql

echo "Granting privileges"
psql -h "$HOST" -p "$PORT" -U "$SUPER" -d cropland -v ON_ERROR_STOP=1 <<'SQL'
GRANT ALL ON ALL TABLES IN SCHEMA public TO cropland;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO cropland;
GRANT CONNECT ON DATABASE cropland TO cropland_ro;
GRANT USAGE ON SCHEMA public TO cropland_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO cropland_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO cropland_ro;
SQL

echo "Done. The cropland database is ready."

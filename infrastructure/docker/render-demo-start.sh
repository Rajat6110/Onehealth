#!/bin/sh
set -e
PGBIN=/usr/lib/postgresql/15/bin
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  mkdir -p "$PGDATA" && chown -R postgres:postgres "$PGDATA"
  su postgres -c "$PGBIN/initdb -D $PGDATA --auth=trust --encoding=UTF8" >/dev/null
  # Small footprint for a 512 MB instance.
  cat >> "$PGDATA/postgresql.conf" <<CONF
listen_addresses = '127.0.0.1'
shared_buffers = 32MB
max_connections = 20
work_mem = 4MB
maintenance_work_mem = 16MB
fsync = off
synchronous_commit = off
CONF
fi
su postgres -c "$PGBIN/pg_ctl -D $PGDATA -l /tmp/postgres.log -w start"
su postgres -c "psql -tc \"SELECT 1 FROM pg_roles WHERE rolname='sentinel'\" | grep -q 1 || psql -c \"CREATE ROLE sentinel LOGIN PASSWORD 'sentinel'\""
su postgres -c "psql -tc \"SELECT 1 FROM pg_database WHERE datname='sentinel'\" | grep -q 1 || createdb -O sentinel sentinel"
su postgres -c "psql -d sentinel -c 'CREATE EXTENSION IF NOT EXISTS postgis'" >/dev/null
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"

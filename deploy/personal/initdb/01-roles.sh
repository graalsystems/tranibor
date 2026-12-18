#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# The first start of a personal installation's database (`deploy/personal/compose.yaml`): one role per
# reader, each with its own password from `secrets.env`, and the superuser's password held by nobody else.
#
# The PostgreSQL image runs this once, on an empty volume. A password changed in `secrets.env` afterwards
# changes nothing here: `ALTER ROLE … PASSWORD` does, inside the database.
set -eu

: "${TRANIBOR_DB_APP_PASSWORD:?the application role's password, from secrets.env}"
: "${TRANIBOR_DB_TEMPORAL_PASSWORD:?Temporal's password, from secrets.env}"
: "${TRANIBOR_DB_LITELLM_PASSWORD:?the gateway's password, from secrets.env}"

# The passwords are read by psql from its environment (`\getenv`, PostgreSQL 15 and later), never passed on
# its command line: a container's process is a process of the host, and any local account reads its argv
# in `/proc/<pid>/cmdline`, where only its own user reads its environment.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv app_password TRANIBOR_DB_APP_PASSWORD
\getenv temporal_password TRANIBOR_DB_TEMPORAL_PASSWORD
\getenv litellm_password TRANIBOR_DB_LITELLM_PASSWORD
-- The platform connects as a role that is no superuser: a superuser ignores row-level security, and the API
-- refuses to start as one in production (`main.py`). The migrations run under it too, so it owns the
-- tables and `FORCE ROW LEVEL SECURITY` applies to it.
CREATE ROLE tranibor_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
GRANT ALL PRIVILEGES ON DATABASE tranibor TO tranibor_app;
GRANT USAGE, CREATE ON SCHEMA public TO tranibor_app;
-- pgvector, created by the superuser: the application role may not create an extension, and the knowledge
-- index would otherwise serve full text only (migration `20261012_1300_knowledge_index.py`).
CREATE EXTENSION IF NOT EXISTS vector;

-- Temporal's two databases, owned by its own role: its server creates and migrates the schemas
-- (`SKIP_DB_CREATE`), never a database, and reads nothing of the platform's.
CREATE ROLE temporal LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'temporal_password';
CREATE DATABASE temporal OWNER temporal;
CREATE DATABASE temporal_visibility OWNER temporal;

-- The gateway's database (the `gateway` profile): its virtual keys and spend.
CREATE ROLE litellm LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'litellm_password';
CREATE DATABASE litellm OWNER litellm;

-- Each database is reached by its own role only: no role connects to another's.
REVOKE ALL ON DATABASE tranibor, temporal, temporal_visibility, litellm FROM PUBLIC;
SQL

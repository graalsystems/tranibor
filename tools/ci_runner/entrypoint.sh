#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# PostgreSQL beside the job (the jobs' `services:` need a Docker socket, which this container has not), then
# one job. Durability is off: the database dies with the container.
set -eu
docker-entrypoint.sh postgres -c fsync=off -c synchronous_commit=off -c full_page_writes=off \
  -c max_connections=300 -c shared_buffers=512MB -c max_locks_per_transaction=256 >/tmp/postgres.log 2>&1 &
until pg_isready -q -h 127.0.0.1 -U tranibor -d tranibor_test; do sleep 0.5; done
cd /runner
jit="$JITCONFIG"; unset JITCONFIG
export HOME=/home/runner
exec setpriv --reuid=runner --regid=runner --init-groups --no-new-privs ./run.sh --jitconfig "$jit"

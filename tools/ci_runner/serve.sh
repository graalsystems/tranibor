#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# `serve.sh <slot>`: one runner slot of the repository `REPOSITORY` names (owner/name). Registers a single-job
# runner (the GitHub token stays here, the container gets a one-use configuration), runs it, starts again.
set -u
# `LABEL` is the label the workflow asks for (`tranibor-heavy` by default, `tranibor-light` for the short jobs);
# `KIND` keeps two kinds of slot apart in the runners' names.
slot="$1"; repo="${REPOSITORY:?the repository served, owner/name}"; label="${LABEL:-tranibor-heavy}"
name="$(hostname -s | tr A-Z a-z)-${KIND:-tranibor}-$slot"
trap 'docker rm -f "$name" >/dev/null 2>&1; exit 0' TERM INT
while true; do
  docker rm -f "$name" >/dev/null 2>&1
  # A runner left registered by a container that died before its job keeps the name: it goes first.
  id=$(gh api "repos/$repo/actions/runners?per_page=100" -q ".runners[]|select(.name==\"$name\")|.id") || { sleep 60; continue; }
  [ -z "$id" ] || gh api -X DELETE "repos/$repo/actions/runners/$id" >/dev/null || { sleep 60; continue; }
  JITCONFIG=$(gh api -X POST "repos/$repo/actions/runners/generate-jitconfig" -f name="$name" \
    -F runner_group_id=1 -f "labels[]=$label" -q .encoded_jit_config) || { sleep 60; continue; }
  export JITCONFIG
  docker run --rm --name "$name" -e JITCONFIG --cpus "$CPUS" --memory "$MEMORY" --memory-swap "$MEMORY" \
    --cpu-shares 512 --pids-limit 4096 --shm-size 1g --cap-drop ALL \
    --cap-add SETUID --cap-add SETGID --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add FOWNER --cap-add KILL \
    tranibor-runner:local &
  wait $!
  sleep 3
done

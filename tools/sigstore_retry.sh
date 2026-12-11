#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run a cosign command again while Sigstore's public transparency log refuses the write.
#
# A keyless signature is only complete once Rekor has logged it: the bundle then holds the proof of
# inclusion that `cosign verify-blob` and `tranibor local up` check. On 2026-12-11 Rekor v1 answered
# writes with intermittent `500 unexpected result from transparency log` for hours (Sigstore's incident:
# the log database's storage limit). cosign tries twice and gives up, and one refused file out of eleven
# stopped the whole release. The signature is never skipped: the command runs again, up to
# SIGSTORE_ATTEMPTS times (12), waiting 20 s more each time and at most 120 s (about 17 minutes in all),
# then fails with cosign's own exit code.
#
# usage: tools/sigstore_retry.sh cosign sign-blob --yes --bundle "$file.sigstore.json" "$file"
set -uo pipefail

attempts="${SIGSTORE_ATTEMPTS:-12}"
step="${SIGSTORE_RETRY_STEP_S:-20}"
ceiling="${SIGSTORE_RETRY_MAX_S:-120}"

if [ "$#" -eq 0 ]; then
  echo "usage: $0 <command> [arguments...]" >&2
  exit 2
fi

for ((attempt = 1; attempt <= attempts; attempt++)); do
  "$@"
  status=$?
  if [ "$status" -eq 0 ]; then
    exit 0
  fi
  if [ "$attempt" -eq "$attempts" ]; then
    echo "sigstore: $1 failed $attempts times, last exit code $status" >&2
    exit "$status"
  fi
  delay=$((attempt * step))
  if [ "$delay" -gt "$ceiling" ]; then
    delay="$ceiling"
  fi
  echo "::warning::sigstore: attempt $attempt of $attempts failed (exit $status), again in ${delay}s" >&2
  sleep "$delay"
done

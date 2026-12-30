#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# The two builds of the phone application (ADR 0394), as a release publishes them (S112-57, docs/app-phone.md):
#
#   tools/android/release.sh --version 1.2.3 [--out dist/phone] [-- <arguments of Gradle>]
#
# Signed with the key of the four ANDROID_KEY* variables; without them every file is UNSIGNED, says so in its
# name and cannot be installed. TRANIBOR_PHONE_HOSTS names the hosts whose invitation links open the
# application. Needs JDK 17 and the Android SDK (ANDROID_HOME).
#
# Writes into --out: the two APK, the bundle Google Play takes (made, never sent), their SHA-256, and
# phone-release.md, which lists per APK its digest and its permissions. A permission that is not in
# tools/android/permissions-<build>.txt, or one of the list that the APK has not, stops the release.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
android=$root/apps/android
phone=$android/phone/build

fail() {
  echo "release.sh: $*" >&2
  exit 1
}

version=""
out=$root/dist/phone
while [ $# -gt 0 ]; do
  case $1 in
    --version) version=${2:-}; shift 2 ;;
    --out) out=${2:?--out takes a directory}; shift 2 ;;
    --) shift; break ;;
    *) fail "unknown argument: $1" ;;
  esac
done

# Android installs an update only over a lower versionCode: MAJOR*10000 + MINOR*100 + PATCH.
[[ $version =~ ^([0-9]{1,4})\.([0-9]{1,2})\.([0-9]{1,2})(-[0-9A-Za-z.-]+)?$ ]] ||
  fail "--version '$version' is not MAJOR.MINOR.PATCH (MINOR and PATCH under 100)"
code=$((10#${BASH_REMATCH[1]} * 10000 + 10#${BASH_REMATCH[2]} * 100 + 10#${BASH_REMATCH[3]}))
[ "$code" -gt 0 ] || fail "--version 0.0.0: Android takes no versionCode of 0"

present=()
missing=()
for name in ANDROID_KEYSTORE_BASE64 ANDROID_KEYSTORE_PASSWORD ANDROID_KEY_ALIAS ANDROID_KEY_PASSWORD; do
  if [ -n "${!name:-}" ]; then present+=("$name"); else missing+=("$name"); fi
done
if [ ${#present[@]} -gt 0 ] && [ ${#missing[@]} -gt 0 ]; then
  fail "a key is four variables, and these are not set: ${missing[*]} (docs/app-phone.md). Nothing was built."
fi
if [ ${#present[@]} -eq 0 ]; then signed=false suffix=-unsigned; else signed=true suffix=""; fi

tools=""
[ -n "${ANDROID_HOME:-}" ] &&
  tools=$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | sort -V | tail -n 1)
[ -x "$tools/aapt2" ] || fail "no Android SDK build tools: set ANDROID_HOME"

# Nothing of an earlier build or release may pass for one of this run.
rm -rf "$phone/outputs/apk" "$phone/outputs/bundle"
mkdir -p "$out"
rm -f "$out"/tranibor-phone-* "$out/phone-release.md"
# The build writes the keystore from the variable: it does not stay.
trap 'rm -rf "$android/app/build/signing" "$phone/signing"' EXIT

(cd "$android" && ./gradlew --no-daemon \
  :phone:assembleStoreRelease :phone:assembleDirectRelease :phone:bundleStoreRelease \
  "-Ptranibor.versionName=$version" "-Ptranibor.versionCode=$code" "$@")

notes=$out/phone-release.md
{
  echo "### Phone application $version"
  echo
  if [ "$signed" = false ]; then
    echo "UNSIGNED: no signing key was given. Android installs none of these files."
  else
    echo "\`store\` asks for no message or call permission; \`direct\` is the build installed from the file."
  fi
} >"$notes"

certificate=""
for build in store direct; do
  made=$phone/outputs/apk/$build/release/phone-$build-release$suffix.apk
  [ -f "$made" ] || fail "the build made no $made"
  name=tranibor-phone-$build-$version$suffix.apk
  cp "$made" "$out/$name"

  permissions=$("$tools/aapt2" dump permissions "$out/$name" |
    sed -n "s/^uses-permission[^:]*: name='\([^']*\)'.*/\1/p" | LC_ALL=C sort -u)
  list=$root/tools/android/permissions-$build.txt
  if ! diff <(grep -v -e '^#' -e '^$' "$list" | LC_ALL=C sort -u) <(echo "$permissions"); then
    fail "$name does not ask what tools/android/permissions-$build.txt says ('>' is new, '<' is gone)"
  fi

  if [ "$signed" = true ]; then
    said=$("$tools/apksigner" verify --print-certs "$out/$name") || fail "$name: the signature does not verify"
    found=$(echo "$said" | sed -n 's/.*certificate SHA-256 digest: \([0-9a-f]\{64\}\).*/\1/p' | head -n 1)
    [ -n "$found" ] || fail "$name: apksigner named no certificate"
    certificate=$found
  fi

  digest=$(sha256sum "$out/$name" | cut -d' ' -f1)
  {
    echo
    echo "#### $name"
    echo
    echo "SHA-256: \`$digest\`"
    echo
    echo "Permissions:"
    echo
    echo "$permissions" | sed 's/.*/- `&`/'
  } >>"$notes"
done

bundle=$phone/outputs/bundle/storeRelease/phone-store-release.aab
[ -f "$bundle" ] || fail "the build made no $bundle"
cp "$bundle" "$out/tranibor-phone-store-$version$suffix.aab"

# The sums of the files a release page gives: the bundle is not one of them.
(cd "$out" && sha256sum tranibor-phone-*.apk >tranibor-phone-SHA256SUMS)

if [ "$signed" = true ]; then
  printf '\nSigning certificate, SHA-256 (`web.phoneCertSha256` of the chart): `%s`\n' "$certificate" >>"$notes"
fi
cat "$notes"
[ -n "${TRANIBOR_PHONE_HOSTS:-}" ] ||
  echo "release.sh: TRANIBOR_PHONE_HOSTS is not set: no invitation link opens the application by itself."
if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "signed=$signed" >>"$GITHUB_OUTPUT"; fi

#!/bin/sh
# Release gates for a built APK. Usage: scripts/check-apk.sh dist/unleashed-web.apk <0|1>
set -eu
apk=$1
network=${2:-0}
tools=${BUILD_TOOLS:?set BUILD_TOOLS to the build-tools directory}

permissions=$("$tools/aapt2" dump permissions "$apk" | grep -c '^uses-permission' || true)
internet=$("$tools/aapt2" dump permissions "$apk" | grep -c 'permission.INTERNET' || true)
expected=$((2 + network))
[ "$permissions" -eq "$expected" ] || { echo "permissions: $permissions, expected $expected"; exit 1; }
[ "$internet" -eq "$network" ] || { echo "INTERNET: $internet, expected $network"; exit 1; }

exported=$("$tools/aapt2" dump xmltree --file AndroidManifest.xml "$apk" | grep -c 'android:exported.*)=true' || true)
[ "$exported" -eq 1 ] || { echo "exported components: $exported, expected 1"; exit 1; }

package=$("$tools/aapt2" dump badging "$apk" | sed -n "s/^package: name='\([^']*\)'.*/\1/p")
[ "$package" = 'dev.unleashed.webapp' ] || { echo "package id changed: $package"; exit 1; }

flag=$("$tools/aapt2" dump xmltree --file AndroidManifest.xml "$apk" |
  grep -A1 'dev.unleashed.network' |
  sed -n 's/.*:value(0x[0-9a-f]*)=\([0-9]*\).*/\1/p' || true)
[ "$flag" = "$network" ] || { echo "network meta-data: '$flag', expected '$network'"; exit 1; }

size=$(wc -c < "$apk")
[ "$size" -le 3000000 ] || { echo "APK is $size bytes, budget 3000000"; exit 1; }

# The signing key must stay the published one: an update only installs over a
# build with the same certificate, and a swap forces every user to reinstall.
recorded=$(dirname "$0")/../signer.sha256
if [ -f "$recorded" ]; then
  want=$(tr -d '[:space:]' < "$recorded")
  got=$("$tools/apksigner" verify --print-certs "$apk" |
    sed -n 's/^Signer #1 certificate SHA-256 digest: //p' | tr -d '[:space:]')
  [ "$got" = "$want" ] || { echo "signer $got, expected $want"; exit 1; }
fi
echo "apk gates ok: $permissions permissions, package $package, $size bytes"

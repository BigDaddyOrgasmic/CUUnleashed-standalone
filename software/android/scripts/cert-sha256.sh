#!/bin/sh
# Prints the signing certificate SHA-256 in the form users compare against the README.
set -eu
apk=$1
"${BUILD_TOOLS:?set BUILD_TOOLS}/apksigner" verify --print-certs "$apk" |
  sed -n 's/^Signer #1 certificate SHA-256 digest: //p'

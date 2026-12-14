#!/bin/sh
# One-time Gradle-free Android build environment for software/android.
# Fedora workstation, x86_64. Installs a JDK 21, the SDK command line tools,
# platform 35 and build-tools 36.06 into $ANDROID_SDK.
set -eu

ANDROID_SDK=${ANDROID_SDK:-$HOME/Android/sdk}
TOOLS_URL=https://dl.google.com/android/repository/commandlinetools-linux-13114758_latest.zip
BUILD_TOOLS=36.0.0

[ "$(uname -m)" = x86_64 ] || { echo "x86_64 only" >&2; exit 1; }

if ! command -v javac >/dev/null 2>&1 || [ "$(javac -version 2>&1 | sed 's/^javac //; s/\..*//')" -lt 21 ]; then
  echo "installing JDK 21"
  if command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y java-21-openjdk-devel
  elif command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update
    sudo apt-get install -y openjdk-21-jdk-headless
  fi
  if [ -d /usr/lib/jvm/java-21-openjdk ]; then
    export JAVA_HOME=/usr/lib/jvm/java-21-openjdk
    export PATH=$JAVA_HOME/bin:$PATH
  fi
fi
javac -version

if [ ! -x "$ANDROID_SDK/cmdline-tools/latest/bin/sdkmanager" ]; then
  echo "installing command line tools"
  mkdir -p "$ANDROID_SDK/cmdline-tools"
  curl -fL -o /tmp/cmdline-tools.zip "$TOOLS_URL"
  unzip -q /tmp/cmdline-tools.zip -d "$ANDROID_SDK/cmdline-tools"
  rm -rf "$ANDROID_SDK/cmdline-tools/latest"
  mv "$ANDROID_SDK/cmdline-tools/cmdline-tools" "$ANDROID_SDK/cmdline-tools/latest"
  rm -f /tmp/cmdline-tools.zip
fi

yes | "$ANDROID_SDK/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$ANDROID_SDK" --licenses >/dev/null
"$ANDROID_SDK/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$ANDROID_SDK" \
  "platforms;android-35" "build-tools;$BUILD_TOOLS"

printf 'ANDROID_SDK=%s\nbuild-tools: %s/%s/aapt2\n' "$ANDROID_SDK" "$ANDROID_SDK" "$BUILD_TOOLS"

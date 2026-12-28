#!/bin/bash
# Installs the test build on the running emulator, starts it twice (a first launch and a
# reopening) and waits each time for the app to say it opened its storage.
set -eu
APP=io.github.stormraider.zenkai
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
for launch in first second; do
  adb logcat -c
  adb shell am start -W -n "$APP/.MainActivity"
  for _ in $(seq 60); do
    adb logcat -d | grep -q "Zenkai ready" && break
    sleep 2
  done
  adb logcat -d | grep "Zenkai ready" || { adb logcat -d | grep -iE "capacitor|chromium|AndroidRuntime|sqlite" | tail -60; exit 1; }
  echo "$launch launch: ok"
  adb shell am force-stop "$APP"
done

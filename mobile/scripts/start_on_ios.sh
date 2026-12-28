#!/bin/bash
# Installs the simulator build, starts it twice (a first launch and a reopening) and
# waits each time for the app to say it opened its storage.
set -eu
APP=io.github.stormraider.zenkai
PHONE=$(xcrun simctl list devices available | grep -m1 -oE 'iPhone.*\(([0-9A-F-]{36})\)' | grep -oE '[0-9A-F-]{36}')
xcrun simctl boot "$PHONE"
xcrun simctl bootstatus "$PHONE"
xcrun simctl install "$PHONE" build/Build/Products/Debug-iphonesimulator/App.app
for launch in first second; do
  : > launch.log
  xcrun simctl launch --console-pty --terminate-running-process "$PHONE" "$APP" > launch.log 2>&1 &
  for _ in $(seq 60); do
    grep -q "Zenkai ready" launch.log && break
    sleep 2
  done
  grep -a "Zenkai ready" launch.log || { tail -80 launch.log; exit 1; }
  echo "$launch launch: ok"
  xcrun simctl terminate "$PHONE" "$APP" || true
done

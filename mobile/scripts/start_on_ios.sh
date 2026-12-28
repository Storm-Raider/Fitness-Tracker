#!/bin/bash
# Installs the simulator build, starts it twice (a first launch and a reopening) and
# waits each time for the app to say it opened its storage. Leaves a screenshot of each
# launch in shots/.
set -eu
APP=io.github.stormraider.zenkai
PHONE=$(xcrun simctl list devices available | grep -m1 -oE 'iPhone.*\(([0-9A-F-]{36})\)' | grep -oE '[0-9A-F-]{36}')
# The app writes its log to a file itself, unbuffered: relayed through simctl's console it
# can sit in a buffer and never arrive. The path may be read as one inside the simulator.
LOG=/tmp/zenkai-launch.log
IN_PHONE="$HOME/Library/Developer/CoreSimulator/Devices/$PHONE/data$LOG"
export SIMCTL_CHILD_NSUnbufferedIO=YES
mkdir -p shots
xcrun simctl boot "$PHONE"
xcrun simctl bootstatus "$PHONE" > /dev/null
xcrun simctl install "$PHONE" build/Build/Products/Debug-iphonesimulator/App.app
said() { cat "$LOG" "$IN_PHONE" 2> /dev/null || true; }
for launch in first second; do
  rm -f "$LOG" "$IN_PHONE"
  date "+%T starting ($launch launch)"
  xcrun simctl launch --terminate-running-process --stdout="$LOG" --stderr="$LOG" "$PHONE" "$APP"
  ready=
  for _ in $(seq 90); do
    if said | grep -a "Zenkai ready"; then ready=yes; break; fi
    sleep 2
  done
  xcrun simctl io "$PHONE" screenshot "shots/$launch.png" || true
  if [ -z "$ready" ]; then
    echo "The app never said it was ready. Its log:"; said | tail -80
    echo "The phone's log:"
    xcrun simctl spawn "$PHONE" log show --last 4m --style compact --predicate 'process == "App"' | tail -80 || true
    exit 1
  fi
  date "+%T $launch launch: ok"
  xcrun simctl terminate "$PHONE" "$APP" || true
done

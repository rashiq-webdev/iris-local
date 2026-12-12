#!/bin/sh
# Pair the EMULATOR with the mock PC (mock_pc.py must be running). Emulator only; never the owner's phone or real PC.
#   sh pair_mock.sh            (ADB_SERVER_PORT=5038, serial emulator-5554)
# It sets the PC address to the mock's loopback address first, so the pairing code never goes to a real address.
set -e
export ADB_SERVER_PORT=5038 PYTHONIOENCODING=utf-8
SERIAL=${SERIAL:-emulator-5554}
case "$SERIAL" in emulator-*) ;; *) echo "emulator only"; exit 2;; esac
L="$(cygpath -u "$LOCALAPPDATA")/OpenJarvisLocal"
HERE="$(cd "$(dirname "$0")" && pwd)"
U="$L/venv/Scripts/python.exe $HERE/android_ui.py --serial $SERIAL"
ADDR=https://127.0.0.1:18766
adb -s $SERIAL shell settings put secure stylus_handwriting_enabled 0
adb -s $SERIAL reverse tcp:18766 tcp:18766 >/dev/null
$U launch >/dev/null; sleep 6
if $U ui | grep -q "Skip setup for now"; then $U tap "Skip setup for now" >/dev/null; sleep 4; fi
$U ui | grep -q "6-digit code" || { echo "not on the Pair screen (already paired?)"; exit 1; }
if ! $U ui | grep -q "127.0.0.1:18766"; then
  $U tap "CHANGE ADDRESS" >/dev/null; sleep 2
  $U ui | python -c "import sys,json;d=json.load(sys.stdin);e=[x for x in d['elements'] if x['clickable'] and x['text'].startswith('https://')][0];print(e['text'])" | while read old; do $U tap "$old" >/dev/null; done
  sleep 1; adb -s $SERIAL shell input keyevent 123
  for i in $(seq 1 60); do adb -s $SERIAL shell input keyevent 67; done
  $U type "$ADDR" >/dev/null; sleep 1; $U tap "SAVE" >/dev/null; sleep 3
fi
CODE=$(curl -s http://127.0.0.1:18767/code | python -c "import sys,json;print(json.load(sys.stdin)['code'])")
$U tap "6-digit code" >/dev/null; sleep 1; $U type "$CODE" >/dev/null; adb -s $SERIAL shell input keyevent 111; sleep 1
$U tap "PAIR" >/dev/null; sleep 6
if $U ui | grep -q "THEY MATCH"; then $U tap "THEY MATCH" >/dev/null; sleep 6; fi
adb -s $SERIAL shell am force-stop com.jarvis.local
$U launch >/dev/null; sleep 7
if $U ui | grep -q "Skip setup for now"; then $U tap "Skip setup for now" >/dev/null; sleep 5; fi
$U ui | grep -q "Welcome back" && echo "paired: Home is showing" || { echo "pairing did not reach Home"; exit 1; }

#!/bin/bash
set -euo pipefail
program=$(realpath "$1")
out=$(realpath "$2")
helper=$(realpath "$3")
mkdir -p "$out"/{home,run,config,data,cache,account,sample}
chmod 700 "$out/run"
export HOME="$out/home" XDG_RUNTIME_DIR="$out/run" XDG_CONFIG_HOME="$out/config" XDG_DATA_HOME="$out/data" XDG_CACHE_HOME="$out/cache"
export XDG_DATA_DIRS=/usr/local/share:/usr/share XDG_SESSION_TYPE=x11 GDK_BACKEND=x11 LIBGL_ALWAYS_SOFTWARE=1
unset WAYLAND_DISPLAY GIO_LAUNCHED_DESKTOP_FILE GIO_LAUNCHED_DESKTOP_FILE_PID FLATPAK_ID
export TG_ISOLATED_PROFILE=account TG_OFFLINE_SEED_UNREAD=3
ulimit -c 0
mkdir -p "$XDG_DATA_HOME/applications" "$XDG_CONFIG_HOME/plank/dock1/launchers"
cat > "$XDG_DATA_HOME/applications/telegram.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Telegram
Exec=$program
Icon=$(dirname "$program")/Logo_64.png
StartupWMClass=org.telegram.desktop
DESKTOP
printf '[PlankDockItemPreferences]\nLauncher=file://%s/applications/telegram.desktop\n' "$XDG_DATA_HOME" > "$XDG_CONFIG_HOME/plank/dock1/launchers/telegram.dockitem"
export NO_AT_BRIDGE=1
openbox >"$out/openbox.log" 2>&1 & wm=$!
xcompmgr >"$out/compositor.log" 2>&1 & compositor=$!
pids=("$wm" "$compositor")
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT
# The private X server has no real user input or account.
setxkbmap -layout us,ru,de
setxkbmap -query | tee "$out/xkb-initial.txt"
"$helper/xkb-group" 0
# A monitor only reads the genuine app's emissions; it never sends a badge.
 /usr/bin/python3 -u "$helper/monitor.py" > "$out/launcher.jsonl" & monitor=$!
pids+=("$monitor")
for i in {1..100}; do grep -q '"event": "ready"' "$out/launcher.jsonl" && break; sleep .1; done
grep -q '"event": "ready"' "$out/launcher.jsonl"
# Real dock, not a mock receiver. Screenshots are saved for human review.
gsettings set net.launchpad.plank.dock.settings:/net/launchpad/plank/docks/dock1/ hide-mode 'none' >"$out/plank-config.log" 2>&1 || true
plank --name dock1 > "$out/plank.log" 2>&1 & dock=$!
pids+=("$dock")
sleep 3
xdotool search --onlyvisible --class plank >"$out/plank-windows.txt" 2>&1 || true
import -window root "$out/00-before.png" || true
"$program" --root "$out/account" --sample "$out/sample" --day > "$out/app.log" 2>&1 & app=$!
pids+=("$app")
printf '%s\n' "$app" > "$out/app-pid"
function badge() {
 /usr/bin/python3 - "$out/launcher.jsonl" "$app" "$1" <<'PY'
import json,sys
rows=[json.loads(line) for line in open(sys.argv[1]) if line.strip()]
pid,count=map(int,sys.argv[2:])
assert any(r.get('pid')==pid and r.get('count')==count and r.get('visible')==(count>0) for r in rows)
PY
}
function report_wait() { local token="$1"; for i in {1..100}; do grep -Fq "$token" "$out/app.log" && return 0; kill -0 "$app" || break; sleep .25; done; echo "Missing native input trace: $token"; return 1; }
rc=0
window=''
for i in {1..120}; do
  window=$(xdotool search --onlyvisible --pid "$app" 2>/dev/null | head -1 || true)
  test -n "$window" && break
  kill -0 "$app" || break
  sleep .5
done
if test -n "$window"; then
  xdotool windowactivate --sync "$window" || rc=1
  xdotool key Shift_L || rc=1
  echo "APP_WINDOW $window"
else rc=1; fi
# The initial count comes from the real offline unread-state seed (three messages, one unread chat).
for i in {1..120}; do badge 1 >/dev/null 2>&1 && break; kill -0 "$app" || break; sleep .5; done
badge 1 || rc=1
xdotool search --onlyvisible --class plank >>"$out/plank-windows.txt" 2>&1 || true
sleep 1
import -window root "$out/01-unread.png" || true
report_wait 'QA_KEYBOARD all=en,ru,de selected=en' || rc=1
for group in 1 2; do
  expected=ru; test "$group" = 2 && expected=de
  "$helper/xkb-group" "$group" | tee -a "$out/xkb-switch.txt" || rc=1
  xdotool key Shift_L || rc=1
  report_wait "QA_KEYBOARD all=en,ru,de selected=$expected" || rc=1
done
setxkbmap -layout us,fr || rc=1
"$helper/xkb-group" 1 | tee -a "$out/xkb-switch.txt" || rc=1
xdotool key Shift_L || rc=1
report_wait 'QA_KEYBOARD all=en,fr selected=fr' || rc=1
import -window root "$out/02-language.png" || true
kill -TERM "$app" || rc=1
for i in {1..100}; do kill -0 "$app" 2>/dev/null || break; sleep .2; done
if kill -0 "$app" 2>/dev/null; then echo 'Application did not quit after SIGTERM'; rc=1; kill -KILL "$app" || true; fi
wait "$app" || rc=1
for i in {1..40}; do badge 0 >/dev/null 2>&1 && break; sleep .1; done
# Zero must occur AFTER the positive update, not merely at startup.
 /usr/bin/python3 - "$out/launcher.jsonl" "$app" <<'PY' || rc=1
import json,sys
rows=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]
actual=[(r['count'],r['visible']) for r in rows if r.get('pid')==int(sys.argv[2])]
print("ACTUAL_APP_LAUNCHER_TRACE",actual)
assert (1,True) in actual
assert (0,False) in actual[actual.index((1,True))+1:],actual
PY
sleep 1
import -window root "$out/03-cleared.png" || true
cat "$out/launcher.jsonl"
grep 'QA_KEYBOARD' "$out/app.log" || true
tail -60 "$out/app.log"
cat "$out/plank.log"
test "$rc" = 0

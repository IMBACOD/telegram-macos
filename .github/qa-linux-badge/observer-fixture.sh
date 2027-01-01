#!/bin/bash
set -euo pipefail
export HOME="$PWD/home" XDG_RUNTIME_DIR="$PWD/runtime"
dbus-run-session -- bash -euc '
  /usr/bin/python3 -u monitor.py > monitor-fixture.jsonl &
  monitor=$!
  trap "kill $monitor 2>/dev/null || true" EXIT
  for i in {1..100}; do grep -q "ready" monitor-fixture.jsonl && break; sleep .05; done
  grep -q "ready" monitor-fixture.jsonl
  /usr/bin/python3 - <<"PY"
from gi.repository import Gio, GLib
import time,os
from pathlib import Path
bus=Gio.bus_get_sync(Gio.BusType.SESSION)
def send(uri,count,visible,typ="x"):
    bus.emit_signal(None,"/com/canonical/unity/launcherentry/telegram","com.canonical.Unity.LauncherEntry","Update",GLib.Variant("(sa{sv})",(uri,{"count":GLib.Variant(typ,count),"count-visible":GLib.Variant("b",visible)})))
    bus.flush_sync(None)
    time.sleep(.2)
Path("fixture-pid.txt").write_text(str(os.getpid()))
send("application://other.desktop",9,True)
send("application://telegram.desktop",9,True,"i")
send("application://telegram.desktop",1,True)
send("application://telegram.desktop",0,False)
time.sleep(.4)
PY
  sleep .3
  cat monitor-fixture.jsonl
  /usr/bin/python3 - <<"PY"
import json
from pathlib import Path
rows=[json.loads(i) for i in Path("monitor-fixture.jsonl").read_text().splitlines()]
assert len(rows)==3,rows
assert rows[0]=={"event":"ready"}
sender=int(Path("fixture-pid.txt").read_text())
assert [(x["pid"],x["count"],x["visible"]) for x in rows[1:]]==[(sender,1,True),(sender,0,False)],rows
assert rows[1]["sender"]==rows[2]["sender"]
print("Observer fixture: wrong URI and wrong integer type excluded, positive and clear accepted with exact source PID.")
PY
'

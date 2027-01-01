#!/usr/bin/python3
"""Read only on the QA session bus. No launcher updates are sent by this monitor."""
import json
import sys
import time
from gi.repository import Gio, GLib

IFACE = "com.canonical.Unity.LauncherEntry"
PATH = "/com/canonical/unity/launcherentry/telegram"
URI = "application://telegram.desktop"
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
pids = {}

def log(record):
    print(json.dumps(record, sort_keys=True), flush=True)

def changed(connection, sender, path, interface, signal, values):
    if (path, interface, signal) != (PATH, IFACE, "Update"):
        return
    if values.get_type_string() != "(sa{sv})":
        return
    uri, properties = values.get_child_value(0), values.get_child_value(1)
    if uri.get_string() != URI:
        return
    count = properties.lookup_value("count", GLib.VariantType.new("x"))
    visible = properties.lookup_value("count-visible", GLib.VariantType.new("b"))
    if count is None or visible is None:
        return
    if sender not in pids:
        try:
            answer = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", "GetConnectionUnixProcessID",
                GLib.Variant("(s)", (sender,)), GLib.VariantType.new("(u)"),
                Gio.DBusCallFlags.NONE, 1500, None)
            pids[sender] = answer.unpack()[0]
        except GLib.Error:
            return
    log({"event":"update","sender":sender,"pid":pids[sender],
         "uri":uri.get_string(),"count":count.get_int64(),
         "visible":visible.get_boolean(),"time":time.monotonic()})

sub = bus.signal_subscribe(None, IFACE, "Update", PATH, URI,
                           Gio.DBusSignalFlags.NONE, changed)
bus.flush_sync(None)
# Barrier: ensure the bus has handled subscription before emitting READY.
bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
    "org.freedesktop.DBus", "GetId", None, GLib.VariantType.new("(s)"),
    Gio.DBusCallFlags.NONE, 1500, None)
log({"event":"ready"})
GLib.MainLoop().run()

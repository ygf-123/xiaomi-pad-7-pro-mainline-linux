#!/usr/bin/env python3
"""Hold an active logind session on seat0 for KDE Plasma.

start-plasma launches KWin without a PAM login session.  systemd-logind only
allows TakeDevice() on /dev/input/event* and /dev/dri/* when seat0 has an
active session.  This helper spawns a ygf-owned leader in system.slice, calls
CreateSession with that leader PID, holds the returned fifo fd open (so the
session does not go to 'closing'), and activates it.
"""
import os
import signal
import subprocess
import sys
import time

import dbus

BUS = dbus.SystemBus()
MGR = dbus.Interface(
    BUS.get_object("org.freedesktop.login1", "/org/freedesktop/login1"),
    "org.freedesktop.login1.Manager")

_uid = 1000
_fifo = None
_sid = None
_leader = None


def create():
    global _fifo, _sid, _leader
    _leader = subprocess.Popen(["/usr/bin/sleep", "infinity"],
                               user=_uid, group=_uid)
    res = MGR.CreateSession(
        dbus.UInt32(_uid), dbus.UInt32(_leader.pid),
        "start-plasma", "wayland", "user", "KDE", "seat0",
        dbus.UInt32(1), "", "", False, "", "", [])
    _sid = str(res[0])
    for item in res:
        if hasattr(item, "take"):
            _fifo = item.take()
            break
    MGR.ActivateSession(_sid)
    with open("/run/muyu-active-session", "w") as f:
        f.write(_sid + "\n")
    sys.stderr.write("[muyu-logind-session] active session %s (leader=%d fifo=%s)\n"
                     % (_sid, _leader.pid, _fifo))
    sys.stderr.flush()


def on_term(*_args):
    try:
        if _sid:
            MGR.ReleaseSession(_sid)
    except Exception:
        pass
    if _fifo is not None:
        os.close(_fifo)
    if _leader is not None:
        _leader.terminate()
    sys.exit(0)


signal.signal(signal.SIGTERM, on_term)
signal.signal(signal.SIGINT, on_term)
create()
while True:
    time.sleep(10)
    try:
        active = BUS.get_object(
            "org.freedesktop.login1", "/org/freedesktop/login1/seat/seat0").Get(
                "org.freedesktop.login1.Seat", "ActiveSession",
                dbus_interface="org.freedesktop.DBus.Properties")
        if str(active[0]) != _sid:
            MGR.ActivateSession(_sid)
    except Exception:
        pass

#!/usr/bin/env python3
"""Suppress KWin/Maliit auto on-screen keyboard while a physical keyboard is attached.

KWin's VirtualKeyboard.active controls automatic activation on text-input focus.
Setting it to false stops Maliit from popping up when the magnetic / Bluetooth
keyboard is connected, while /usr/local/bin/run-kbd can still forceActivate it
manually. A manual toggle writes a 120s grace timestamp to
/run/user/1000/vkbd-manual-until so this guard does not immediately hide it again.
"""
import os
import subprocess
import time

BUS = "unix:path=/run/user/1000/bus"
UNTIL = "/run/user/1000/vkbd-manual-until"
LOG = "/tmp/vkbd-guard.log"
IFACE = "org.kde.kwin.VirtualKeyboard"


def qdbus(*args):
    base = ["/usr/bin/env", "DBUS_SESSION_BUS_ADDRESS=" + BUS, "/usr/bin/qdbus",
            "org.kde.KWin", "/VirtualKeyboard"] + list(args)
    # runuser refuses non-root callers; when already running as ygf (systemd
    # User=ygf or start-plasma), talk to the session bus directly.
    cmd = (["/usr/sbin/runuser", "-u", "ygf", "--"] + base) if os.geteuid() == 0 else base
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    if r.returncode != 0 and r.stderr.strip():
        raise RuntimeError(r.stderr.strip()[:200])
    return r.stdout.strip()


def get_active():
    return qdbus("org.freedesktop.DBus.Properties.Get", IFACE, "active") == "true"


def get_visible():
    return qdbus("org.freedesktop.DBus.Properties.Get", IFACE, "visible") == "true"


def set_active(val):
    return qdbus("org.freedesktop.DBus.Properties.Set", IFACE, "active",
                 "true" if val else "false")


def physical_keyboard_present():
    try:
        text = open("/proc/bus/input/devices").read()
    except Exception:
        return False
    for block in text.split("\n\n"):
        name = ""
        for line in block.splitlines():
            if line.startswith("N: Name="):
                name = line.split('"')[1] if '"' in line else ""
                break
        low = name.lower()
        if "keyboard" not in low:
            continue
        # Ignore our own uinput virtual keyboard used by legacy touch-kbd.py
        if low.startswith("muyu-touchkbd"):
            continue
        return True
    return False


def manual_grace():
    try:
        return time.time() < float(open(UNTIL).read().strip())
    except Exception:
        return False


def main():
    last = None
    while True:
        try:
            phys = physical_keyboard_present()
            active = get_active()
            # Only an explicit manual toggle via run-kbd (manual_grace) may override
            # physical-keyboard suppression. Treating get_visible() as user intent let
            # any accidental OSK pop-up set active=true permanently while a physical
            # keyboard was attached, so the OSK kept reappearing.
            if not phys:
                want = True
            elif manual_grace():
                want = active
            else:
                want = False
            if want != active:
                set_active(want)
                state = (phys, want)
                if state != last:
                    with open(LOG, "a") as f:
                        f.write("%s phys_kbd=%s vkbd_active=%s\n" %
                                (time.strftime("%H:%M:%S"), phys, want))
                    last = state
        except Exception as e:
            try:
                with open(LOG, "a") as f:
                    f.write("%s ERR %r\n" % (time.strftime("%H:%M:%S"), e))
            except Exception:
                pass
        time.sleep(2)


if __name__ == "__main__":
    main()

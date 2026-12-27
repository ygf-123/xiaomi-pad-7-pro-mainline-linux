#!/usr/bin/env python3
# Minimal logind-compatible D-Bus bridge for KWin Wayland on non-systemd muyu chroot.
# Implements org.freedesktop.login1 (Manager, Session, Seat) so KWin's LogindSession
# can TakeDevice/ReleaseDevice. Opens device nodes directly as root and passes fds.
import os
import subprocess
import time
import dbus
import dbus.service
import dbus.mainloop.glib
from gi.repository import GLib

PROPS_IFACE = "org.freedesktop.DBus.Properties"
BUS_NAME = "org.freedesktop.login1"
BASE_PATH = "/org/freedesktop/login1"
SESS_ID = "c1"
SESS_PATH = BASE_PATH + "/session/" + SESS_ID
SEAT_ID = "seat0"
SEAT_PATH = BASE_PATH + "/seat/" + SEAT_ID
LOG = "/tmp/muyu-logind-bridge.log"


def log(msg):
    with open(LOG, "a") as f:
        f.write(time.strftime("%F %T ") + msg + "\n")


def find_dev_by_rdev(major, minor):
    # Fast path: /sys/dev/char/<major>:<minor>/dev points to devname
    sys_link = f"/sys/dev/char/{major}:{minor}/uevent"
    try:
        for line in open(sys_link):
            if line.startswith("DEVNAME="):
                name = line.strip().split("=", 1)[1]
                p = "/dev/" + name
                if os.path.exists(p):
                    return p
    except Exception:
        pass
    for d in ("/dev/dri", "/dev/input", "/dev/snd", "/dev/dri/by-path"):
        try:
            for name in os.listdir(d):
                p = os.path.join(d, name)
                try:
                    st = os.stat(p)
                    if st.st_rdev == os.makedev(major, minor) and os.path.exists(p):
                        return p
                except Exception:
                    pass
        except Exception:
            pass
    return None


POWER_ACTION = "/usr/local/sbin/muyu-power-action.sh"


def _can_state(state):
    try:
        return "yes" if state in open("/sys/power/state").read().split() else "no"
    except Exception:
        return "no"


def _can_hibernate():
    # Hibernate needs both kernel 'disk' state and an active resume-capable swap.
    try:
        swaps = open("/proc/swaps").read().splitlines()[1:]
        return "yes" if _can_state("disk") == "yes" and swaps else "no"
    except Exception:
        return "no"


def _schedule_action(action):
    # Delay slightly so the D-Bus reply reaches KDE before we suspend/reboot/poweroff.
    def run():
        try:
            subprocess.Popen([POWER_ACTION, action], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            log(f"scheduled power action: {action}")
        except Exception as e:
            log(f"power action {action} failed: {e}")
        return False
    GLib.timeout_add(300, run)


class LogindRoot(dbus.service.Object):
    def __init__(self, bus):
        super().__init__(bus, BASE_PATH)

    def _close_fd(self, fd, _major, _minor):
        try:
            os.close(fd)
        except Exception:
            pass
        return False

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="s", out_signature="o")
    def GetSession(self, sid):
        log(f"GetSession({sid})")
        return dbus.ObjectPath(SESS_PATH)

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="u", out_signature="o")
    def GetSessionByPID(self, pid):
        log(f"GetSessionByPID({pid})")
        return dbus.ObjectPath(SESS_PATH)

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="", out_signature="s")
    def CanSuspend(self):
        return _can_state("mem")

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="", out_signature="s")
    def CanHibernate(self):
        return _can_hibernate()

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="", out_signature="s")
    def CanReboot(self):
        return "yes"

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="", out_signature="s")
    def CanPowerOff(self):
        return "yes"

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="", out_signature="s")
    def CanShutdown(self):
        return "yes"

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="", out_signature="")
    def PowerOff(self):
        log("PowerOff() requested")
        _schedule_action("poweroff")

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="", out_signature="")
    def Reboot(self):
        log("Reboot() requested")
        _schedule_action("reboot")

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="b", out_signature="")
    def Suspend(self, interactive):
        log(f"Suspend(interactive={interactive}) requested")
        _schedule_action("suspend")

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="b", out_signature="")
    def Hibernate(self, interactive):
        log(f"Hibernate(interactive={interactive}) requested")
        _schedule_action("hibernate")

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="ssss", out_signature="h")
    def Inhibit(self, what, who, why, mode):
        log(f"Inhibit(what={what}, who={who}, mode={mode})")
        r, w = os.pipe()
        os.close(w)
        GLib.timeout_add(1500, self._close_fd, r, 0, 0)
        return dbus.types.UnixFd(r)

    @dbus.service.method("org.freedesktop.login1.Manager", in_signature="", out_signature="a(ssssuu)")
    def ListInhibitors(self):
        return dbus.Array([], signature="(ssssuu)")

    @dbus.service.signal("org.freedesktop.login1.Manager", signature="b")
    def PrepareForSleep(self, start):
        pass

    @dbus.service.signal("org.freedesktop.login1.Manager", signature="b")
    def PrepareForShutdown(self, start):
        pass


class LogindSeat(dbus.service.Object):
    PROPS = {
        "Id": dbus.String(SEAT_ID),
        "CanTTY": dbus.Boolean(True),
        "CanGraphical": dbus.Boolean(True),
    }

    def __init__(self, bus):
        super().__init__(bus, SEAT_PATH)

    def _get(self, prop):
        if prop == "ActiveSession":
            return dbus.Struct((dbus.String(SESS_ID), dbus.ObjectPath(SESS_PATH)), signature=None)
        if prop == "Sessions":
            return dbus.Array([dbus.Struct((dbus.String(SESS_ID), dbus.ObjectPath(SESS_PATH)))], signature="(so)")
        return self.PROPS.get(prop)

    @dbus.service.method(PROPS_IFACE, in_signature="ss", out_signature="v")
    def Get(self, iface, prop):
        v = self._get(prop)
        if v is None:
            raise dbus.exceptions.DBusException("No such property", name="org.freedesktop.DBus.Error.InvalidArgs")
        return v

    @dbus.service.method(PROPS_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        d = dict(self.PROPS)
        d["ActiveSession"] = self._get("ActiveSession")
        d["Sessions"] = self._get("Sessions")
        return d

    @dbus.service.method(PROPS_IFACE, in_signature="ssv", out_signature="")
    def Set(self, iface, prop, val):
        pass


class LogindSession(dbus.service.Object):
    def __init__(self, bus):
        super().__init__(bus, SESS_PATH)
        self._fds = []

    @dbus.service.method("org.freedesktop.login1.Session", in_signature="b", out_signature="")
    def TakeControl(self, force):
        log(f"TakeControl(force={force})")

    @dbus.service.method("org.freedesktop.login1.Session", in_signature="", out_signature="")
    def ReleaseControl(self):
        log("ReleaseControl()")

    @dbus.service.method("org.freedesktop.login1.Session", in_signature="uu", out_signature="hb")
    def TakeDevice(self, major, minor):
        path = find_dev_by_rdev(major, minor)
        log(f"TakeDevice({major},{minor}) -> path={path}")
        if not path:
            raise dbus.exceptions.DBusException(f"Device {major}:{minor} not found",
                                              name="org.freedesktop.DBus.Error.NotSupported")
        fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
        # Close bridge's local copy shortly after reply serialization so bridge
        # never retains DRM master or stale device refs after clients exit.
        GLib.timeout_add(1500, self._close_fd, fd, major, minor)
        return (dbus.types.UnixFd(fd), False)

    def _close_fd(self, fd, major, minor):
        try:
            os.close(fd)
            log(f"closed bridge local fd for {major}:{minor} (fd={fd})")
        except Exception as e:
            log(f"close fd err: {e}")
        return False

    @dbus.service.method("org.freedesktop.login1.Session", in_signature="uu", out_signature="")
    def ReleaseDevice(self, major, minor):
        log(f"ReleaseDevice({major},{minor})")

    @dbus.service.method("org.freedesktop.login1.Session", in_signature="", out_signature="")
    def Activate(self):
        log("Activate()")

    @dbus.service.method("org.freedesktop.login1.Session", in_signature="", out_signature="")
    def Lock(self):
        pass

    @dbus.service.method("org.freedesktop.login1.Session", in_signature="u", out_signature="")
    def SwitchTo(self, vt):
        log(f"SwitchTo({vt})")

    @dbus.service.method(PROPS_IFACE, in_signature="ss", out_signature="v")
    def Get(self, iface, prop):
        v = self._prop(prop)
        if v is None:
            raise dbus.exceptions.DBusException(f"No such property {prop}", name="org.freedesktop.DBus.Error.InvalidArgs")
        return v

    @dbus.service.method(PROPS_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        keys = ["Id", "Name", "Class", "Type", "Active", "State", "VTNr", "Seat", "Desktop", "Display", "CanStart"]
        return {k: self._prop(k) for k in keys}

    @dbus.service.method(PROPS_IFACE, in_signature="ssv", out_signature="")
    def Set(self, iface, prop, val):
        pass

    def _prop(self, prop):
        table = {
            "Id": dbus.String(SESS_ID),
            "Name": dbus.String("muyu"),
            "Class": dbus.String("user"),
            "Type": dbus.String("wayland"),
            "Active": dbus.Boolean(True),
            "State": dbus.String("active"),
            "VTNr": dbus.UInt32(1),
            "Desktop": dbus.String("KDE"),
            "Display": dbus.String(""),
            "CanStart": dbus.Boolean(True),
            "IdleHint": dbus.Boolean(False),
            "IdleSinceHint": dbus.UInt64(0),
            "IdleSinceHintMonotonic": dbus.UInt64(0),
        }
        if prop == "Seat":
            return dbus.Struct((dbus.String(SEAT_ID), dbus.ObjectPath(SEAT_PATH)))
        return table.get(prop)


def main():
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    # Well-known name with queue=False (replace=False, allow_replacement=False)
    bus.request_name(BUS_NAME, dbus.bus.NAME_FLAG_DO_NOT_QUEUE)
    LogindRoot(bus)
    LogindSeat(bus)
    LogindSession(bus)
    log("bridge started on system bus")
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()

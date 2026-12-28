#!/usr/bin/env python3
"""Backlight / idle-blank / lid-close daemon for muyu non-systemd Linux.

- After IDLE_SEC seconds without input, blank the screen (backlight=0).
- Hardware lid hall sensor (gpio-keys SW_LID on event4): closing the keyboard
  cover blanks the screen immediately and locks the session; opening restores it.
- Any input (keyboard, touchpad, mouse, screen keyboard, power key) wakes it.
  2026-12-28: if SW_LID stays latched at 1 (keyboard cover detached / folded),
  touch or key activity still wakes the panel and clears the latch instead of
  leaving the tablet stuck on a blank screen that ignores input.
- Never triggers system suspend or hibernate.
"""
import glob
import os
import select
import struct
import subprocess
import time

BL_PATHS = [
    "/sys/class/backlight/ktz8866-backlight/brightness",
    "/sys/class/backlight/ktz8866-backlight-sec/brightness",
]
DEFAULT_BL = 500
KBD_BL_PATH = "/sys/class/leds/nanosic::kbd_backlight/brightness"
DEFAULT_KBD_BL = 50
IDLE_SEC = 60
EV = struct.Struct("qqHHi")
EV_SW = 0x05
SW_LID = 0x00
EVIOCGSW = 0x8004451b  # _IOR('E', 0x1b, int)


def read_bl():
    vals = []
    for p in BL_PATHS:
        try:
            vals.append(int(open(p).read().strip()))
        except Exception:
            vals.append(0)
    return vals


def set_bl(v):
    for p in BL_PATHS:
        try:
            open(p, "w").write(str(v))
        except Exception:
            pass


def read_kbd_bl():
    try:
        return int(open(KBD_BL_PATH).read().strip())
    except Exception:
        return 0


def set_kbd_bl(v):
    try:
        open(KBD_BL_PATH, "w").write(str(v))
    except Exception:
        pass


def blank_all():
    """Turn off both screen backlights and the magnetic keyboard backlight."""
    set_bl(0)
    set_kbd_bl(0)


def unblank_all(bl_val, kbd_val):
    set_bl(bl_val)
    set_kbd_bl(kbd_val)


def lock_session():
    # Desktop session runs as ygf (uid 1000); root cannot talk to its session bus.
    if os.path.exists("/run/user/1000/bus") and os.path.isdir("/home/ygf"):
        cmd = ["/usr/sbin/runuser", "-u", "ygf", "--", "/usr/bin/env",
               "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus",
               "/usr/bin/qdbus", "org.kde.screensaver", "/ScreenSaver", "Lock"]
    else:
        env = dict(os.environ)
        env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/0/bus"
        cmd = ["/usr/bin/qdbus", "org.kde.screensaver", "/ScreenSaver", "Lock"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=5)
        with open("/tmp/pwrkey-lock.log", "a") as f:
            f.write("%s lock rc=%d out=%r err=%r\n" % (
                time.strftime("%H:%M:%S"), r.returncode, r.stdout[:200], r.stderr[:200]))
    except Exception as e:
        with open("/tmp/pwrkey-lock.log", "a") as f:
            f.write("%s lock ERR %r\n" % (time.strftime("%H:%M:%S"), e))


def read_lid_state():
    mask = 0
    for p in sorted(glob.glob("/dev/input/event*")):
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
            buf = bytearray(4)
            try:
                import fcntl
                fcntl.ioctl(fd, EVIOCGSW, buf)
                mask |= struct.unpack("<I", buf)[0]
            finally:
                os.close(fd)
        except Exception:
            pass
    return bool(mask & (1 << SW_LID))


def open_inputs():
    fds = {}
    for p in sorted(glob.glob("/dev/input/event*")):
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
            fds[fd] = p
        except Exception:
            pass
    return fds


def refresh_inputs(fds):
    known = set(fds.values())
    for p in sorted(glob.glob("/dev/input/event*")):
        if p in known:
            continue
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
            fds[fd] = p
        except Exception:
            pass


def log_sw(code, val):
    try:
        with open("/tmp/pwrkey-lid.log", "a") as f:
            f.write("%s SW code=%d val=%d\n" % (time.strftime("%H:%M:%S"), code, val))
    except Exception:
        pass


def main():
    cur = read_bl()
    last_val = max(cur) if max(cur) > 0 else DEFAULT_BL
    kbd_cur = read_kbd_bl()
    kbd_last = kbd_cur if kbd_cur > 0 else DEFAULT_KBD_BL
    off = max(cur) == 0
    lid_closed = read_lid_state()
    if lid_closed or off:
        blank_all()
        off = True
    last_activity = time.monotonic()
    fds = {}

    while True:
        refresh_inputs(fds)
        now = time.monotonic()
        if lid_closed:
            if not off:
                blank_all()
                off = True
        elif not off and now - last_activity >= IDLE_SEC:
            cur = read_bl()
            if max(cur) > 0:
                last_val = max(cur)
            kbd_cur = read_kbd_bl()
            if kbd_cur > 0:
                kbd_last = kbd_cur
            blank_all()
            off = True

        # Detect screen blanked by another component (KDE sleep / DPMS):
        # treat as off so touch or power key can wake it, and remember latest brightness.
        if not off:
            cur = read_bl()
            if max(cur) > 0:
                last_val = max(cur)
                kcur = read_kbd_bl()
                if kcur > 0:
                    kbd_last = kcur
            else:
                off = True

        try:
            r, _, _ = select.select(list(fds.keys()), [], [], 0.5)
        except Exception:
            time.sleep(0.5)
            fds = open_inputs()
            continue

        activity = False
        pwr_press = False
        lid_event = None
        for fd in r:
            try:
                while True:
                    data = os.read(fd, EV.size * 32)
                    if len(data) < EV.size:
                        break
                    for i in range(len(data) // EV.size):
                        _, _, typ, code, val = EV.unpack_from(data, i * EV.size)
                        if typ == EV_SW:
                            log_sw(code, val)
                            if code == SW_LID:
                                lid_event = val
                        elif typ == 1:  # EV_KEY (including mouse buttons / power key)
                            activity = True
                            if code == 116 and val == 1:
                                pwr_press = True
                        elif typ == 3:  # EV_ABS (touchpad / touchscreen movement)
                            activity = True
                        elif typ == 2:  # EV_REL (mouse movement)
                            activity = True
            except BlockingIOError:
                break
            except OSError:
                try:
                    os.close(fd)
                except Exception:
                    pass
                fds.pop(fd, None)

        if lid_event is not None:
            if lid_event == 1 and not lid_closed:
                lid_closed = True
                cur = read_bl()
                if max(cur) > 0:
                    last_val = max(cur)
                kbd_cur = read_kbd_bl()
                if kbd_cur > 0:
                    kbd_last = kbd_cur
                blank_all()
                off = True
                lock_session()
                last_activity = time.monotonic()
            elif lid_event == 0 and lid_closed:
                lid_closed = False
                unblank_all(last_val, kbd_last)
                off = False
                last_activity = time.monotonic()
            continue

        if lid_closed:
            # The hall switch can stay latched at "closed" (detached / folded keyboard
            # cover).  Never swallow user input: any touch / key / power press wakes the
            # panel and releases the lid latch until the next real SW_LID event.
            if pwr_press or activity:
                lid_closed = False
                unblank_all(last_val, kbd_last)
                off = False
                last_activity = time.monotonic()
            continue

        if pwr_press:
            if off or max(read_bl()) == 0:
                unblank_all(last_val, kbd_last)
                off = False
            else:
                cur = read_bl()
                if max(cur) > 0:
                    last_val = max(cur)
                kbd_cur = read_kbd_bl()
                if kbd_cur > 0:
                    kbd_last = kbd_cur
                blank_all()
                off = True
            last_activity = time.monotonic()
        elif activity:
            if off or max(read_bl()) == 0:
                unblank_all(last_val, kbd_last)
                off = False
            last_activity = time.monotonic()


if __name__ == "__main__":
    main()

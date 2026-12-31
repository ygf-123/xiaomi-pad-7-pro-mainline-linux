#!/usr/bin/env python3
"""Backlight / idle-blank / lid-close daemon for muyu non-systemd Linux.

- After IDLE_SEC seconds without input, blank the screen (backlight=0).
- Hardware lid hall sensor (gpio-keys SW_LID on event4): closing the keyboard
  cover blanks the screen immediately and locks the session; opening restores it.
- Any input (keyboard, touchpad, mouse, screen keyboard, power key) wakes it.
  2026-12-28: if SW_LID stays latched at 1 (keyboard cover detached / folded),
  touch or key activity still wakes the panel and clears the latch instead of
  leaving the tablet stuck on a blank screen that ignores input.
- Blank only via backlight brightness (never DPMS bl_power=4): PowerDevil DPMS
  off makes the DRM panel unprepare, and the NT36532 drm_panel_follower then
  disables its SPI IRQ, so touch events can never reach this daemon to wake it.
  bl_power=0 is restored on unblank as a safety net if anything else blanked DPMS.
- Tiered power saving: after IDLE_SEC blank the backlight only (touch-to-wake).
  After AUTO_SUSPEND_SEC (default 300s) of continued blank inactivity, enter real
  kernel s2idle via systemctl suspend (power key to wake, muyu-resume.service
  restores backlight/BT/usb0). The delay and the "lock before suspend" switch
  come from /home/ygf/.config/muyu-power.conf (edited by muyu-power-settings.py):
      auto_suspend_minutes=5   # 0 disables the auto suspend
      lock_on_suspend=true     # lock the session right before suspending
  Override the delay for tests via /run/muyu-auto-suspend-sec (seconds, 0
  disables) or temporarily block with /run/muyu-no-auto-suspend.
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
BL_POWER_PATHS = [
    "/sys/class/backlight/ktz8866-backlight/bl_power",
    "/sys/class/backlight/ktz8866-backlight-sec/bl_power",
]
# DRM connector DPMS state: "Off" means the panel was unprepared, which on
# this board also kills the NT36532 touchscreen SPI IRQ (no wake possible).
DPMS_PATHS = [
    "/sys/class/drm/card0/card0-DSI-1/dpms",
]
DEFAULT_BL = 500
KBD_BL_PATH = "/sys/class/leds/nanosic::kbd_backlight/brightness"
DEFAULT_KBD_BL = 50
IDLE_SEC = 180
DEFAULT_SUSPEND_MIN = 5
AUTO_SUSPEND_SEC = DEFAULT_SUSPEND_MIN * 60
AUTO_SUSPEND_CONF = "/run/muyu-auto-suspend-sec"
POWER_CONF = "/home/ygf/.config/muyu-power.conf"
NO_AUTO_SUSPEND_FLAG = "/run/muyu-no-auto-suspend"
AUTOSUSPEND_LOG = "/tmp/pwrkey-autosuspend.log"
FAKE_SLEEP_BL = "/run/muyu-fake-sleep-bl"


def read_power_conf():
    """Return (auto_suspend_minutes, lock_on_suspend) from the user's settings file.

    Missing or malformed values fall back to the defaults (5 min, lock on).
    """
    minutes = DEFAULT_SUSPEND_MIN
    lock = True
    try:
        with open(POWER_CONF) as f:
            for raw in f:
                line = raw.strip()
                if not line or line[0] in "#;[":
                    continue
                if "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if key == "auto_suspend_minutes":
                    try:
                        minutes = max(0, int(val))
                    except Exception:
                        pass
                elif key == "lock_on_suspend":
                    lock = val.lower() in ("1", "true", "yes", "on")
    except Exception:
        pass
    return minutes, lock


def auto_suspend_sec():
    try:
        return max(0, int(open(AUTO_SUSPEND_CONF).read().strip()))
    except Exception:
        pass
    return read_power_conf()[0] * 60


def lock_on_suspend():
    return read_power_conf()[1]


def log_autosuspend(msg):
    try:
        with open(AUTOSUSPEND_LOG, "a") as f:
            f.write("%s %s\n" % (time.strftime("%F %T"), msg))
    except Exception:
        pass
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


def read_bl_power():
    vals = []
    for p in BL_POWER_PATHS:
        try:
            vals.append(int(open(p).read().strip()))
        except Exception:
            vals.append(0)
    return vals


def read_dpms():
    """Connector DPMS state as seen by the kernel ("On"/"Off"/"")."""
    for p in DPMS_PATHS:
        try:
            return open(p).read().strip()
        except Exception:
            pass
    return ""


def session_env():
    """Environment for a command that must talk to the ygf KWin session."""
    return ["/usr/bin/setpriv", "--reuid=1000", "--regid=1000",
            "--clear-groups", "--bounding-set=-all", "/usr/bin/env",
            "HOME=/home/ygf", "USER=ygf", "LOGNAME=ygf",
            "XDG_RUNTIME_DIR=/run/user/1000",
            "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus",
            "WAYLAND_DISPLAY=wayland-0", "DISPLAY=:0",
            "QT_QPA_PLATFORM=wayland"]


def force_dpms_on(timeout=8):
    """Ask KWin to enable the output again (kicks the panel back into life)."""
    if not os.path.exists("/run/user/1000/bus"):
        return False
    try:
        r = subprocess.run(session_env() + ["/usr/bin/kscreen-doctor", "--dpms", "on"],
                           capture_output=True, timeout=timeout)
        log_autosuspend("force_dpms_on rc=%d" % r.returncode)
        return r.returncode == 0
    except Exception as exc:
        log_autosuspend("force_dpms_on failed: %r" % (exc,))
        return False


def _panel_power_up():
    """Keep the panel prepared (bl_power=0) so the touchscreen IRQ stays alive."""
    for p in BL_POWER_PATHS:
        try:
            if open(p).read().strip() != "0":
                open(p, "w").write("0")
        except Exception:
            pass


def restore_dpms_on():
    """Undo FB_BLANK_POWERDOWN (4) if another component blanked the panel via DPMS.

    CRITICAL: with bl_power=4 the DRM panel is unprepared, and the NT36532
    drm_panel_follower then disables its SPI IRQ.  Touch events can never
    arrive while the panel is in that state, so a screen that "will not wake
    up" (touch dead, on-screen keyboard dead, launcher/battery not repainted)
    is almost always this.  Brightness must be written before bl_power=0:
    setting brightness while the backlight is latched in powerdown re-blanks
    the panel, which is why unblank_all() orders the writes this way.
    """
    _panel_power_up()
    if read_dpms().lower() == "off":
        force_dpms_on()


def blank_all():
    """Turn off both screen backlights and the magnetic keyboard backlight.

    Only brightness is written: the panel stays prepared (bl_power=0) so the
    touchscreen IRQ remains enabled and any touch can wake the device again.
    """
    set_bl(0)
    set_kbd_bl(0)
    _panel_power_up()


def unblank_all(bl_val, kbd_val):
    set_bl(bl_val)
    set_kbd_bl(kbd_val)
    _panel_power_up()
    if read_dpms().lower() == "off":
        force_dpms_on()


def _screensaver_dbus(*args, timeout=5):
    # Desktop session runs as ygf (uid 1000); root cannot talk to its session bus.
    #
    # NEVER use runuser/su/sudo here: those go through PAM and create a NEW
    # logind session on seat0 (session c12, c14, ... in journal).  logind then
    # switches the active session away from the KWin session and drops DRM
    # master on KWin's /dev/dri/card0 file description.  On this kernel
    # DRM_IOCTL_MODE_ATOMIC requires DRM_MASTER, so every later commit from
    # KWin fails with -EACCES ("kwin_wayland_drm: Setting dpms mode failed!"):
    # the compositor can no longer flip frames -> frozen desktop / black screen
    # after resume (observed 2026-12-30 22:25, 22:42, 22:52, 23:16, 23:22).
    # setpriv only calls setresuid()/setresgid() and does not touch PAM/logind.
    if os.path.exists("/run/user/1000/bus") and os.path.isdir("/home/ygf"):
        cmd = ["/usr/bin/setpriv", "--reuid=1000", "--regid=1000",
               "--clear-groups", "--bounding-set=-all", "/usr/bin/env",
               "HOME=/home/ygf", "USER=ygf", "LOGNAME=ygf",
               "XDG_RUNTIME_DIR=/run/user/1000",
               "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus",
               "/usr/bin/qdbus", "org.kde.screensaver", "/ScreenSaver"] + list(args)
    else:
        env = dict(os.environ)
        env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/0/bus"
        cmd = ["/usr/bin/qdbus", "org.kde.screensaver", "/ScreenSaver"] + list(args)
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def _log_lock(line):
    try:
        with open("/tmp/pwrkey-lock.log", "a") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), line))
    except Exception:
        pass


def lock_session():
    try:
        r = _screensaver_dbus("Lock")
        _log_lock("lock rc=%d out=%r err=%r" % (
            r.returncode, r.stdout[:200], r.stderr[:200]))
        return r.returncode == 0
    except Exception as e:
        _log_lock("lock ERR %r" % (e,))
        return False


def screen_locked():
    try:
        r = _screensaver_dbus("GetActive", timeout=3)
        return r.returncode == 0 and r.stdout.decode("utf-8", "replace").strip() == "true"
    except Exception:
        return False


def wait_screen_locked(timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if screen_locked():
            return True
        time.sleep(0.25)
    return False


def _greeter_pid():
    """Return the pid of the real kscreenlocker_greet process, else None.

    Match on /proc/<pid>/exe (the executable actually running): a cmdline
    substring scan also matches unrelated shells/ssh commands that merely
    mention "kscreenlocker_greet" in their arguments (that bug made an old
    wait look successful within 0.0s).
    """
    for p in glob.glob("/proc/[0-9]*"):
        try:
            exe = os.readlink(p + "/exe")
        except OSError:
            continue
        if exe.endswith("/kscreenlocker_greet"):
            return p.rsplit("/", 1)[-1]
    return None


def _kwin_session_id():
    """logind session id (XDG_SESSION_ID) of the running kwin_wayland."""
    for p in glob.glob("/proc/[0-9]*/comm"):
        try:
            with open(p) as f:
                if f.read().strip() != "kwin_wayland":
                    continue
            with open(p.replace("/comm", "/environ"), "rb") as f:
                env = f.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        for kv in env:
            if kv.startswith("XDG_SESSION_ID="):
                return kv.split("=", 1)[1].strip()
        return None
    return None


def _locked_hint_true():
    """True once logind reports LockedHint=yes for the Wayland session.

    ksld calls SetLockedHint(true) from KSldApp::lockScreenShown(), which KWin
    emits when the lock window's first frame was presented (or after a 1s
    fallback timer), so it is the earliest reliable "lock is up" signal.
    """
    sid = _kwin_session_id()
    if not sid:
        return False
    try:
        r = subprocess.run(["/usr/bin/loginctl", "show-session", sid,
                            "-p", "LockedHint"],
                           capture_output=True, timeout=4)
        out = r.stdout.decode("utf-8", "replace").strip()
    except Exception:
        return False
    return out == "LockedHint=yes"


def wait_lock_screen_shown(total_timeout=15.0, hint_wait=6.0, settle=3.0):
    """Wait until the lock screen is really up before letting the system freeze.

    GetActive flips to true as soon as KSldApp enters AcquiringLock, i.e.
    BEFORE kscreenlocker_greet has started/presented anything.  Suspending in
    that window freezes the greeter mid-startup; after resume the lock window
    is never ready for painting, so KWin finds no lock surface for touch and
    the screen looks like an unresponsive desktop (seen 2026-12-30 22:26,
    "Detected a touch move that never has been down").

    Require the real greeter process AND (when available within hint_wait
    seconds) logind LockedHint=yes, then wait `settle` more seconds so the
    first frames / QML are done before flushing the system to disk.
    """
    t0 = time.monotonic()
    pid = None
    greeter_t = None
    hint_t = None
    while True:
        now = time.monotonic()
        if pid is None:
            pid = _greeter_pid()
            if pid:
                greeter_t = now
        if hint_t is None and pid is not None and _locked_hint_true():
            hint_t = now
        if pid is not None and (hint_t is not None or (now - t0) >= hint_wait):
            break
        if (now - t0) >= total_timeout:
            break
        time.sleep(0.15)
    if pid is None:
        _log_lock("lock_wait: greeter not found within %.1fs" % (
            time.monotonic() - t0))
        return False
    time.sleep(settle)
    _log_lock("lock_wait: greeter pid=%s at %.2fs lockedhint=%s settle=%.1fs total=%.2fs" % (
        pid,
        (greeter_t - t0) if greeter_t is not None else -1.0,
        ("yes@%.2fs" % (hint_t - t0)) if hint_t is not None else "no",
        settle, time.monotonic() - t0))
    return True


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
    restore_dpms_on()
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
    blank_since = None if not off else time.monotonic()
    last_suspend_try = 0.0
    last_conf_logged = None
    last_dpms_check = 0.0
    fds = {}

    while True:
        refresh_inputs(fds)
        now = time.monotonic()
        conf_now = (auto_suspend_sec(), int(lock_on_suspend()))
        if conf_now != last_conf_logged:
            last_conf_logged = conf_now
            log_autosuspend("config auto_suspend=%ds lock_on_suspend=%d" % conf_now)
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

        # Nobody may leave the panel in FB_BLANK_POWERDOWN: that unprepares
        # the DRM panel, which disables the NT36532 SPI IRQ and makes the
        # touchscreen unable to wake the device (see restore_dpms_on).  Undo
        # such a blank as soon as it appears, without waiting for input.
        if read_bl_power() != [0, 0]:
            _panel_power_up()

        # Same for the connector itself: if KWin/PowerDevil left the output
        # "Off" while we are not blanked, turn it back on.  Rate limited, a
        # kscreen-doctor round trip costs a few ms.
        if now - last_dpms_check >= 3.0:
            last_dpms_check = now
            if not off and read_dpms().lower() == "off":
                log_autosuspend("connector Off while active -> forcing DPMS on")
                force_dpms_on()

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

        # Tiered power saving: short blank stays touch-to-wake; long blank
        # without any input enters real s2idle for battery savings.
        if off and not lid_closed:
            if max(read_bl()) > 0:
                # Backlight was restored by muyu-resume.service or another component.
                off = False
                blank_since = None
                last_activity = now
            else:
                if blank_since is None:
                    blank_since = now
                limit = auto_suspend_sec()
                if (limit > 0 and (now - blank_since) >= limit
                        and (now - last_suspend_try) >= 60
                        and not os.path.exists(NO_AUTO_SUSPEND_FLAG)):
                    last_suspend_try = now
                    lock = lock_on_suspend()
                    try:
                        locked = -1
                        greeter = -1
                        if lock:
                            # Lock first and wait until KDE reports the screen as
                            # locked, then wait for the greeter to be actually up
                            # and painted before freezing the system.
                            lock_session()
                            locked = 1 if wait_screen_locked(5.0) else 0
                            if locked:
                                greeter = 1 if wait_lock_screen_shown() else 0
                        # Remember brightness: s2idle may blank the panel and the
                        # post-resume hook needs this to light it back up.
                        try:
                            with open(FAKE_SLEEP_BL, "w") as f:
                                f.write("%d\n" % (last_val if last_val > 0 else 500))
                        except Exception:
                            pass
                        subprocess.Popen(
                            ["/usr/bin/systemctl", "--no-block", "suspend"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        log_autosuspend("triggered after %.0fs blank lock=%d locked=%d greeter=%d" % (
                            now - blank_since, lock, locked, greeter))
                    except Exception as e:
                        log_autosuspend("trigger ERR %r" % (e,))
        else:
            blank_since = None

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

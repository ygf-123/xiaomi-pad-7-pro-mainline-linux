#!/usr/bin/env python3
"""Xiaomi magnetic keyboard touchpad -> configurable click / gesture mapper.

The WN8030 touchpad HID reports up to 4 fingers (ABS_MT_SLOT 0..7) but only a
single BTN_LEFT button, so libinput/KWin cannot offer proper multi-finger taps
or custom gestures.  This daemon grabs /dev/input/eventN ("Xiaomi Touchpad")
with EVIOCGRAB, interprets taps / clicks / swipes itself and emits a standard
virtual mouse + keyboard through /dev/uinput.  Because it uses EVIOCGRAB, no
udev rule is needed and KWin automatically regains the raw touchpad if this
daemon stops.

Config: /home/ygf/.config/muyu-touchpad.conf  (key=value, edited by
muyu-touchpad-settings.py, re-read on every gesture and every 2 seconds).
"""
import fcntl
import os
import select
import struct
import subprocess
import sys
import time

CONF = "/home/ygf/.config/muyu-touchpad.conf"
DEV_NAME = "Xiaomi Touchpad"

# Linux input event constants
EV_SYN, EV_KEY, EV_ABS, EV_REL = 0x00, 0x01, 0x03, 0x02
ABS_X, ABS_Y = 0x00, 0x01
ABS_MT_SLOT = 0x2F
ABS_MT_POSITION_X, ABS_MT_POSITION_Y = 0x35, 0x36
ABS_MT_TRACKING_ID = 0x39
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 272, 273, 274
BTN_TOUCH = 330
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0, 1, 6, 8

UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_RELBIT = 0x40045566
EVIOCGRAB = 0x40044590

# action id -> (label, kind, codes)
# kind: none | mouse (single click) | double (two clicks) | key | combo
ACTIONS = {
    "none": ("无操作", "none", []),
    "leftclick": ("鼠标左键 / 确定", "mouse", [BTN_LEFT]),
    "rightclick": ("鼠标右键 / 菜单", "mouse", [BTN_RIGHT]),
    "middleclick": ("鼠标中键", "mouse", [BTN_MIDDLE]),
    "doubleclick": ("双击左键", "double", [BTN_LEFT]),
    "esc": ("返回 / 取消 (Esc)", "key", [1]),
    "enter": ("回车 / 确定 (Enter)", "key", [28]),
    "space": ("空格 / 翻页 (Space)", "key", [57]),
    "tab": ("Tab", "key", [15]),
    "backspace": ("退格 (Backspace)", "key", [14]),
    "home": ("主页 (Home)", "key", [102]),
    "end": ("末尾 (End)", "key", [107]),
    "pageup": ("上一页 (PageUp)", "key", [104]),
    "pagedown": ("下一页 (PageDown)", "key", [109]),
    "back": ("返回 (Back)", "key", [158]),
    "volup": ("音量 +", "key", [115]),
    "voldown": ("音量 −", "key", [114]),
    "mute": ("静音", "key", [113]),
    "playpause": ("播放 / 暂停", "key", [164]),
    "print": ("截图 (Print)", "key", [210]),
    "launcher": ("应用启动器 (Meta)", "key", [125]),
    "lockscreen": ("锁屏 (Meta+L)", "combo", [125, 38]),
    "alttab": ("切换窗口 (Alt+Tab)", "combo", [56, 15]),
    "altleft": ("浏览器后退 (Alt+←)", "combo", [56, 105]),
    "altright": ("浏览器前进 (Alt+→)", "combo", [56, 106]),
    "closewin": ("关闭窗口 (Alt+F4)", "combo", [56, 61]),
    "workspaceleft": ("切换工作区 ← (Ctrl+Alt+←)", "combo", [29, 56, 105]),
    "workspaceright": ("切换工作区 → (Ctrl+Alt+→)", "combo", [29, 56, 106]),
}

DEFAULT = {
    "single_tap": "leftclick",
    "double_tap": "none",
    "two_finger_tap": "rightclick",
    "three_finger_tap": "middleclick",
    "four_finger_tap": "none",
    "long_press": "rightclick",
    "press": "follow",          # follow = 1 finger left, 2 right, 3 middle
    "two_finger_swipe": "scroll",   # scroll | direction | <action>
    "two_finger_swipe_up": "none",
    "two_finger_swipe_down": "none",
    "two_finger_swipe_left": "none",
    "two_finger_swipe_right": "none",
    "three_finger_swipe_up": "launcher",
    "three_finger_swipe_down": "alttab",
    "three_finger_swipe_left": "altleft",
    "three_finger_swipe_right": "altright",
    "four_finger_swipe_up": "none",
    "four_finger_swipe_down": "none",
    "four_finger_swipe_left": "none",
    "four_finger_swipe_right": "none",
    "pointer_speed": "0.28",
    "scroll_speed": "1.0",
    "natural_scroll": "true",
    "tap_threshold": "80",      # ABS units (~2.4 mm, 33 units/mm)
    "swipe_threshold": "140",   # ABS units (~4.2 mm)
    "double_tap_ms": "260",
    "long_press_ms": "550",
}

KEYBOARD_CODES = sorted({
    code for _, kind, codes in ACTIONS.values()
    if kind in ("key", "combo") for code in codes
})
MOUSE_CODES = [BTN_LEFT, BTN_RIGHT, BTN_MIDDLE]
REL_CODES = [REL_X, REL_Y, REL_HWHEEL, REL_WHEEL]


def log(msg):
    print("[muyu-touchpad] %s" % msg, flush=True)


def find_event():
    name = None
    handlers = None
    try:
        with open("/proc/bus/input/devices", encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.rstrip("\n")
                if line.startswith("N: Name="):
                    name = line.split("=", 1)[1].strip().strip('"')
                elif line.startswith("H: Handlers="):
                    handlers = line.split("=", 1)[1].split()
                elif not line.strip():
                    if name == DEV_NAME and handlers:
                        for h in handlers:
                            if h.startswith("event"):
                                return "/dev/input/" + h
                    name = None
                    handlers = None
    except OSError:
        pass
    return None


def read_conf():
    conf = dict(DEFAULT)
    try:
        with open(CONF, encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line[0] in "#;[" or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if k in conf:
                    conf[k] = v
    except OSError:
        pass
    return conf


def num(conf, key, default, lo=0.0, hi=10.0):
    try:
        return max(lo, min(hi, float(conf.get(key, default))))
    except ValueError:
        return default


def make_uinput(name, key_codes, rel_codes=()):
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
    for code in key_codes:
        fcntl.ioctl(fd, UI_SET_KEYBIT, code)
    if rel_codes:
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_REL)
        for code in rel_codes:
            fcntl.ioctl(fd, UI_SET_RELBIT, code)
    buf = struct.pack("<80sHHHHi", name.encode()[:79], 0x03, 0x1D6B,
                      0x0104, 0x0001, 0) + b"\x00" * 1024
    os.write(fd, buf)
    fcntl.ioctl(fd, UI_DEV_CREATE)
    return fd


def emit(fd, ev_type, code, value):
    os.write(fd, struct.pack("llHHi", 0, 0, ev_type, code, value))


def sync(fd):
    emit(fd, EV_SYN, 0, 0)


def find_uinput_node(name):
    """Return /dev/input/eventN for a uinput device created by us."""
    import glob
    for p in glob.glob("/sys/class/input/event*/device/name"):
        try:
            if open(p).read().strip() == name:
                return "/dev/input/" + p.split("/")[-3]
        except OSError:
            pass
    return None


def apply_flat_accel(force=False):
    """Force KWin's libinput accel profile to flat on our virtual mouse.

    libinput 1.25 ignores LIBINPUT_ACCEL_PROFILE udev properties, so we set
    the profile on KWin's live libinput device via its DBus interface.  This is
    what removes the 1.0x -> 2.0x adaptive jump that made the pointer feel
    inconsistent.  Re-applied periodically in case KWin restarts.
    """
    node = find_uinput_node("muyu touchpad virtual mouse")
    if not node:
        return False
    sysname = os.path.basename(node)
    obj = "/org/kde/KWin/InputDevice/" + sysname
    iface = "org.kde.KWin.InputDevice"
    base = ["runuser", "-u", "ygf", "--", "env",
            "XDG_RUNTIME_DIR=/run/user/1000",
            "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus",
            "busctl", "--user"]
    try:
        cur = subprocess.run(
            base + ["get-property", "org.kde.KWin", obj, iface,
                    "pointerAccelerationProfileFlat"],
            capture_output=True, text=True, timeout=3)
        if cur.returncode == 0 and cur.stdout.strip() == "b true" and not force:
            return True
        res = subprocess.run(
            base + ["set-property", "org.kde.KWin", obj, iface,
                    "pointerAccelerationProfileFlat", "b", "true"],
            capture_output=True, text=True, timeout=3)
        if res.returncode == 0:
            log("KWin pointer accel profile -> flat (%s)" % sysname)
            return True
        elif "No such object path" not in res.stderr:
            log("KWin flat accel failed: %s" % res.stderr.strip())
    except (OSError, subprocess.SubprocessError) as e:
        log("KWin flat accel error: %s" % e)
    return False


def click(mouse, code):
    emit(mouse, EV_KEY, code, 1)
    sync(mouse)
    time.sleep(0.02)
    emit(mouse, EV_KEY, code, 0)
    sync(mouse)


def fire_action(kbd, mouse, action, conf=None):
    act = ACTIONS.get(action, ACTIONS["none"])
    _, kind, codes = act
    if kind == "none":
        return
    if kind == "mouse":
        click(mouse, codes[0])
    elif kind == "double":
        click(mouse, codes[0])
        time.sleep(0.07)
        click(mouse, codes[0])
    elif kind == "key":
        emit(kbd, EV_KEY, codes[0], 1)
        sync(kbd)
        time.sleep(0.02)
        emit(kbd, EV_KEY, codes[0], 0)
        sync(kbd)
    elif kind == "combo":
        for c in codes:
            emit(kbd, EV_KEY, c, 1)
            sync(kbd)
            time.sleep(0.012)
        time.sleep(0.02)
        for c in reversed(codes):
            emit(kbd, EV_KEY, c, 0)
            sync(kbd)
            time.sleep(0.01)


def resolve_swipe(conf, fingers, direction):
    """Return the action id configured for an N-finger swipe in direction."""
    mode_key = {2: "two_finger_swipe", 3: "three_finger_swipe",
                4: "four_finger_swipe"}.get(fingers)
    prefix = {2: "two", 3: "three", 4: "four"}.get(fingers)
    if not mode_key or not prefix:
        return "none"
    mode = conf.get(mode_key, "scroll" if fingers == 2 else "direction")
    if mode in ACTIONS and mode != "direction":
        return mode
    return conf.get("%s_finger_swipe_%s" % (prefix, direction), "none")


class TouchpadState:
    """Tracks MT slots, tap/swipe/long-press/press state machines."""

    def __init__(self, kbd, mouse):
        self.kbd = kbd
        self.mouse = mouse
        self.slot = 0
        self.slots = {}          # slot -> {id, x, y, ox, oy, maxdist}
        self.conf = read_conf()
        self.last_conf = os.path.getmtime(CONF) if os.path.exists(CONF) else 0
        self.active = False      # fingers on surface
        self.start_time = 0.0
        self.max_n = 0
        self.gesture_max_dist = 0.0
        self.mode = "idle"       # idle | touch | swipe | press
        self.swipe_n = 0
        self.swipe_fired = False
        self.swipe_dx = 0.0
        self.swipe_dy = 0.0
        self.swipe_acc = [0.0, 0.0]  # fractional accumulator for scroll
        self.long_press_done = False
        self.press_btn = None
        self.press_drag = False
        self.pending_press = False
        self.btn_touch = 0
        self.pending_single = None   # (timestamp, ) when waiting for double tap
        self.last_pointer = (0.0, 0.0)
        self.ptr_acc = [0.0, 0.0]
        self.last_centroid = (0.0, 0.0)

    def maybe_reload(self):
        try:
            mt = os.path.getmtime(CONF)
        except OSError:
            return
        if mt != self.last_conf:
            self.last_conf = mt
            self.conf = read_conf()
            log("config reloaded")

    def n_fingers(self):
        # Slots whose position has not been reported yet must not count: an
        # unpositioned slot would drag the centroid to (0,0) for one frame.
        return sum(1 for s in self.slots.values()
                   if s["id"] >= 0 and s["ox"] is not None and s["oy"] is not None)

    def centroid(self):
        pts = [(s["x"], s["y"]) for s in self.slots.values()
               if s["id"] >= 0 and s["ox"] is not None and s["oy"] is not None]
        if not pts:
            return 0.0, 0.0
        return (sum(p[0] for p in pts) / len(pts),
                sum(p[1] for p in pts) / len(pts))

    def clear_slots(self):
        self.slots.clear()
        self.slot = 0

    def on_event(self, ev_type, code, value):
        c = self.conf
        if ev_type == EV_ABS:
            if code == ABS_MT_SLOT:
                self.slot = value
            elif code == ABS_MT_TRACKING_ID:
                if value < 0:
                    self.slots.pop(self.slot, None)
                else:
                    self.slots[self.slot] = {
                        "id": value, "x": 0, "y": 0,
                        "ox": None, "oy": None, "maxdist": 0.0,
                    }
            elif code in (ABS_MT_POSITION_X, ABS_MT_POSITION_Y):
                s = self.slots.get(self.slot)
                if s is None or s["id"] < 0:
                    return
                if code == ABS_MT_POSITION_X:
                    s["x"] = value
                    if s["ox"] is None:
                        s["ox"] = value
                else:
                    s["y"] = value
                    if s["oy"] is None:
                        s["oy"] = value
                if s["ox"] is not None and s["oy"] is not None:
                    d = ((s["x"] - s["ox"]) ** 2 +
                         (s["y"] - s["oy"]) ** 2) ** 0.5
                    if d > s["maxdist"]:
                        s["maxdist"] = d
            return

        if ev_type == EV_KEY:
            if code == BTN_TOUCH:
                self.btn_touch = value
                if value == 0 and self.mode != "press":
                    self.clear_slots()
            elif code == BTN_LEFT:
                if value == 1 and self.mode != "press":
                    # Defer to SYN_REPORT so all MT slots of this frame are known
                    self.pending_press = True
                elif value == 0:
                    if self.pending_press:
                        self.pending_press = False
                        self.on_press(1)
                    if self.mode == "press":
                        self.on_press(0)
            return

        if ev_type != EV_SYN or code != 0:
            return

        # ---- SYN_REPORT: process a complete frame ----
        if self.pending_press:
            self.pending_press = False
            self.on_press(1)

        n = self.n_fingers()
        now = time.time()
        tap_lim = num(c, "tap_threshold", 80, 20, 400)
        swipe_lim = num(c, "swipe_threshold", 140, 40, 600)
        frame_dist = max((s["maxdist"] for s in self.slots.values() if s["id"] >= 0),
                         default=0.0)
        self.gesture_max_dist = max(self.gesture_max_dist, frame_dist)
        max_dist = self.gesture_max_dist

        if self.mode == "press":
            # Physical clickpad press: allow 1-finger drag while held
            if n <= 1:
                self.move_pointer()
            return

        if self.pending_single is not None and now - self.pending_single[0] >= \
                num(c, "double_tap_ms", 260, 80, 800) / 1000.0:
            self.pending_single = None
            fire_action(self.kbd, self.mouse, c.get("single_tap", "leftclick"))

        if n == 0:
            if self.active:
                self.on_lift(now, max_dist, tap_lim)
            self.active = False
            self.mode = "idle"
            self.gesture_max_dist = 0.0
            # A new contact may start anywhere on the pad; never carry the
            # previous contact's coordinates into the next gesture.
            self.last_pointer = (0.0, 0.0)
            self.last_centroid = (0.0, 0.0)
            self.ptr_acc = [0.0, 0.0]
            self.clear_slots()
            return

        if not self.active:
            self.active = True
            self.start_time = now
            self.max_n = n
            self.gesture_max_dist = frame_dist
            self.mode = "touch"
            self.swipe_fired = False
            self.swipe_dx = self.swipe_dy = 0.0
            self.long_press_done = False
            self.swipe_acc = [0.0, 0.0]
            # Establish a fresh pointer baseline at the current finger
            # position; otherwise the first frame emits a huge REL delta
            # (the "pointer jumps" symptom).
            self.last_pointer = self.centroid()
            self.last_centroid = self.last_pointer
            self.ptr_acc = [0.0, 0.0]
            return

        self.max_n = max(self.max_n, n)

        if self.mode == "touch":
            if n == 1:
                # Keep the baseline current on every frame, but only emit
                # motion once we are past the tap threshold (no catch-up jump).
                self.move_pointer(allow_emit=(max_dist > tap_lim * 0.6))
                # Long press detection
                if (not self.long_press_done and
                        now - self.start_time >= num(c, "long_press_ms", 550, 150, 2000) / 1000.0 and
                        max_dist < tap_lim):
                    self.long_press_done = True
                    fire_action(self.kbd, self.mouse, c.get("long_press", "rightclick"))
            else:
                # Multi-finger swipe once movement exceeds tap threshold
                if max_dist >= max(tap_lim, swipe_lim * 0.6):
                    self.mode = "swipe"
                    self.swipe_n = n
                    self.swipe_fired = False
                    self.swipe_dx = self.swipe_dy = 0.0
                    cx, cy = self.centroid()
                    self.last_centroid = (cx, cy)
            return

        if self.mode == "swipe":
            if n != self.swipe_n:
                # Keep tracking the largest finger group; do not restart gesture
                self.swipe_n = max(self.swipe_n, n)
            cx, cy = self.centroid()
            dx = cx - self.last_centroid[0]
            dy = cy - self.last_centroid[1]
            self.last_centroid = (cx, cy)
            # A finger being added/removed shifts the centroid abruptly; do not
            # turn that into a scroll or swipe burst.
            if abs(dx) > 400 or abs(dy) > 400:
                self.swipe_acc = [0.0, 0.0]
                return
            fingers = min(4, max(2, self.swipe_n))
            mode = c.get("two_finger_swipe", "scroll") if fingers == 2 else "direction"
            if fingers == 2 and mode == "scroll":
                self.do_scroll(dx, dy)
            elif not self.swipe_fired:
                self.swipe_dx += dx
                self.swipe_dy += dy
                direction = self.direction_of(self.swipe_dx, self.swipe_dy)
                if direction and (abs(self.swipe_dx) ** 2 + self.swipe_dy ** 2) ** 0.5 >= swipe_lim:
                    self.swipe_fired = True
                    act = resolve_swipe(c, fingers, direction)
                    log("swipe %d-finger %s -> %s" % (fingers, direction, act))
                    fire_action(self.kbd, self.mouse, act)

    def direction_of(self, dx, dy):
        if abs(dx) < 1 and abs(dy) < 1:
            return None
        if abs(dx) > abs(dy):
            return "right" if dx > 0 else "left"
        return "down" if dy > 0 else "up"

    def move_pointer(self, allow_emit=True):
        cx, cy = self.centroid()
        dx, dy = cx - self.last_pointer[0], cy - self.last_pointer[1]
        self.last_pointer = (cx, cy)
        # Guard against corrupt frames / slot reuse / missed finger lift:
        # >400 ABS units (~12 mm) in one frame is not a real finger motion.
        if abs(dx) > 400 or abs(dy) > 400:
            self.ptr_acc = [0.0, 0.0]
            return
        # Calibrated to physical size: touchpad 3047u/33u/mm x 2031u/37u/mm
        # (92.3 x 54.9 mm), screen 1333x890 logical px on ~236.6 x 157.9 mm
        # (5.635 px/mm). 0.1708 px/unit = 1:1 physical; 0.28 ~= 1.64x, linear.
        if not allow_emit:
            self.ptr_acc = [0.0, 0.0]
            return
        speed = num(self.conf, "pointer_speed", 0.28, 0.05, 3.0)
        self.ptr_acc[0] += dx * speed
        self.ptr_acc[1] += dy * speed * 0.9  # 33 vs 37 units/mm aspect correction
        ix, iy = int(self.ptr_acc[0]), int(self.ptr_acc[1])
        self.ptr_acc[0] -= ix
        self.ptr_acc[1] -= iy
        # Guard against corrupt single-frame jumps; harmless in normal use
        ix = max(-160, min(160, ix))
        iy = max(-160, min(160, iy))
        if ix or iy:
            emit(self.mouse, EV_REL, REL_X, ix)
            if iy:
                emit(self.mouse, EV_REL, REL_Y, iy)
            sync(self.mouse)

    def do_scroll(self, dx, dy):
        c = self.conf
        speed = num(c, "scroll_speed", 1.0, 0.2, 4.0)
        sign = -1.0 if c.get("natural_scroll", "true").lower() in ("1", "true", "yes") else 1.0
        div = 90.0 / speed
        self.swipe_acc[0] += dx * sign
        self.swipe_acc[1] += dy * sign
        v = int(self.swipe_acc[1] / div)
        h = int(self.swipe_acc[0] / div)
        self.swipe_acc[1] -= v * div
        self.swipe_acc[0] -= h * div
        if v or h:
            if v:
                emit(self.mouse, EV_REL, REL_WHEEL, v)
            if h:
                emit(self.mouse, EV_REL, REL_HWHEEL, h)
            sync(self.mouse)

    def on_press(self, value):
        c = self.conf
        if value == 1:
            n = max(1, self.n_fingers())
            mode = c.get("press", "follow")
            if mode == "follow":
                act = {1: "leftclick", 2: "rightclick", 3: "middleclick"}.get(n, "none")
            else:
                act = mode
            _, kind, codes = ACTIONS.get(act, ACTIONS["none"])
            self.press_btn = codes[0] if kind == "mouse" else None
            self.press_drag = (n <= 1 and self.press_btn == BTN_LEFT)
            self.mode = "press"
            cx, cy = self.centroid()
            self.last_pointer = (cx, cy)
            self.ptr_acc = [0.0, 0.0]
            if self.press_btn is not None:
                emit(self.mouse, EV_KEY, self.press_btn, 1)
                sync(self.mouse)
            elif kind in ("key", "combo"):
                fire_action(self.kbd, self.mouse, act)
            log("press %d-finger -> %s" % (n, act))
        else:
            if self.press_btn is not None:
                emit(self.mouse, EV_KEY, self.press_btn, 0)
                sync(self.mouse)
            self.press_btn = None
            self.press_drag = False
            # Keep tracking fingers still on the pad (for pointer motion),
            # but suppress a spurious tap when they lift.
            self.mode = "touch"
            self.long_press_done = True
            self.start_time = time.time()
            cx, cy = self.centroid()
            self.last_pointer = (cx, cy)
            self.ptr_acc = [0.0, 0.0]

    def on_lift(self, now, max_dist, tap_lim):
        c = self.conf
        self.maybe_reload()
        if self.long_press_done or self.mode == "swipe":
            return
        if max_dist >= tap_lim:
            return
        n = min(4, max(1, self.max_n))
        tap_key = {1: "single_tap", 2: "two_finger_tap",
                   3: "three_finger_tap", 4: "four_finger_tap"}[n]
        act = c.get(tap_key, "none")
        if n == 1 and c.get("double_tap", "none") in ACTIONS and \
                c.get("double_tap", "none") != "none":
            if self.pending_single is not None:
                self.pending_single = None
                fire_action(self.kbd, self.mouse, c["double_tap"])
                log("double_tap -> %s" % c["double_tap"])
            else:
                self.pending_single = (now,)
            return
        if self.pending_single is not None:
            self.pending_single = None
            fire_action(self.kbd, self.mouse, c.get("single_tap", "leftclick"))
        log("tap %d-finger -> %s" % (n, act))
        fire_action(self.kbd, self.mouse, act)


def main():
    kbd = make_uinput("muyu touchpad virtual kbd", KEYBOARD_CODES)
    mouse = make_uinput("muyu touchpad virtual mouse", MOUSE_CODES, REL_CODES)
    time.sleep(0.4)
    st = TouchpadState(kbd, mouse)
    # initialize pointer reference so the first frame does not jump
    st.last_pointer = (0.0, 0.0)
    st.ptr_acc = [0.0, 0.0]
    st.last_centroid = (0.0, 0.0)
    ev_fd = None
    dev = None
    last_reload = time.time()
    last_accel = 0.0
    # Give KWin time to register the new virtual mouse, then force flat accel.
    for _ in range(6):
        time.sleep(1.0)
        if apply_flat_accel(force=True):
            break

    try:
        while True:
            now = time.time()
            if now - last_reload > 2.0:
                last_reload = now
                st.maybe_reload()
            if now - last_accel > 20.0:
                last_accel = now
                apply_flat_accel()
            if ev_fd is None or find_event() != dev:
                new_dev = find_event()
                if new_dev:
                    try:
                        fd = os.open(new_dev, os.O_RDONLY | os.O_NONBLOCK)
                        fcntl.ioctl(fd, EVIOCGRAB, 1)
                        if ev_fd is not None:
                            try:
                                fcntl.ioctl(ev_fd, EVIOCGRAB, 0)
                                os.close(ev_fd)
                            except OSError:
                                pass
                        ev_fd, dev = fd, new_dev
                        log("grabbed %s" % dev)
                    except OSError as e:
                        log("grab %s failed: %s" % (new_dev, e))
                elif ev_fd is not None:
                    try:
                        fcntl.ioctl(ev_fd, EVIOCGRAB, 0)
                        os.close(ev_fd)
                    except OSError:
                        pass
                    ev_fd, dev = None, None
                    log("touchpad detached")
            if ev_fd is None:
                time.sleep(0.5)
                continue
            try:
                rd, _, _ = select.select([ev_fd], [], [], 0.4)
            except (OSError, ValueError):
                continue
            if not rd:
                continue
            try:
                data = os.read(ev_fd, 24 * 32)
            except OSError:
                try:
                    fcntl.ioctl(ev_fd, EVIOCGRAB, 0)
                    os.close(ev_fd)
                except OSError:
                    pass
                ev_fd, dev = None, None
                continue
            for i in range(0, len(data) - 23, 24):
                _sec, _usec, ev_type, code, value = struct.unpack(
                    "llHHi", data[i:i + 24])
                st.on_event(ev_type, code, value)
    except KeyboardInterrupt:
        pass
    finally:
        if ev_fd is not None:
            try:
                fcntl.ioctl(ev_fd, EVIOCGRAB, 0)
                os.close(ev_fd)
            except OSError:
                pass
        for fd in (kbd, mouse):
            try:
                fcntl.ioctl(fd, UI_DEV_DESTROY)
                os.close(fd)
            except OSError:
                pass


if __name__ == "__main__":
    main()

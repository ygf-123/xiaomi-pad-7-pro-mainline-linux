#!/usr/bin/env python3
"""Xiaomi Focus Pen side buttons -> configurable keyboard / mouse actions.

Reads the NT36532 Stylus input device (without grabbing it, so drawing apps
still receive the raw BTN_STYLUS / BTN_STYLUS2 / BTN_STYLUS3 events) and, when
one of the three pen buttons is pressed, injects a configurable action through
uinput virtual keyboard / mouse devices.

Config: /home/ygf/.config/muyu-pen-keys.conf  (edited by
muyu-pen-keys-settings.py, re-read on every button event so changes apply
immediately).

Note: the NT36532 driver only reports stylus buttons while the pen is hovering
above the screen (stylus frames), so the pen must be within ~1-2 cm of the
display when pressing a side button.
"""
import fcntl
import os
import struct
import sys
import time

CONF = "/home/ygf/.config/muyu-pen-keys.conf"
DEV_NAME = "Novatek NT36532 Stylus"

# evdev key codes for the three pen buttons -> config key names
BTN_KEYS = {
    331: "key1",  # BTN_STYLUS  (BLE code 0x4e)
    332: "key2",  # BTN_STYLUS2 (BLE code 0x4b)
    329: "key3",  # BTN_STYLUS3 (BLE code 0x6e)
}
KEY_NAMES = ("key1", "key2", "key3")

# action id -> (label, kind, codes)
# kind: "none" | "key" (keyboard keys, held while button held)
#       | "combo" (keys pressed together, released together) | "mouse"
ACTIONS = {
    "none": ("无操作", "none", []),
    "pageup": ("上一页 (PageUp)", "key", [104]),
    "pagedown": ("下一页 (PageDown)", "key", [109]),
    "esc": ("返回 / 取消 (Esc)", "key", [1]),
    "home": ("文档开头 (Home)", "key", [102]),
    "end": ("文档末尾 (End)", "key", [107]),
    "space": ("空格 / 翻页 (Space)", "key", [57]),
    "backspace": ("退格 (Backspace)", "key", [14]),
    "enter": ("回车 (Enter)", "key", [28]),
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
    "rightclick": ("鼠标右键", "mouse", [273]),
    "middleclick": ("鼠标中键", "mouse", [274]),
    "leftclick": ("鼠标左键", "mouse", [272]),
}
DEFAULT = {"key1": "pageup", "key2": "pagedown", "key3": "esc"}

# Linux input event constants
EV_SYN, EV_KEY = 0x00, 0x01
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565

KEYBOARD_CODES = sorted({
    code
    for _, kind, codes in ACTIONS.values()
    if kind in ("key", "combo")
    for code in codes
})
MOUSE_CODES = sorted({
    code
    for _, kind, codes in ACTIONS.values()
    if kind == "mouse"
    for code in codes
})


def log(msg):
    print("[muyu-pen-keys] %s" % msg, flush=True)


def find_event():
    """Return /dev/input/eventN for the NT36532 Stylus by scanning procfs."""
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
                if not line or line[0] in "#;" or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if k in KEY_NAMES and v in ACTIONS:
                    conf[k] = v
    except OSError:
        pass
    return conf


def make_uinput(name, codes):
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
    for code in codes:
        fcntl.ioctl(fd, UI_SET_KEYBIT, code)
    # input_id: BUS_USB, vendor 0x1d6b, product 0x0104, version 1
    buf = struct.pack("<80sHHHHi", name.encode()[:79], 0x03, 0x1D6B, 0x0104, 0x0001, 0) + b"\x00" * 1024
    os.write(fd, buf)
    fcntl.ioctl(fd, UI_DEV_CREATE)
    return fd


def emit(fd, ev_type, code, value):
    os.write(fd, struct.pack("llHHi", 0, 0, ev_type, code, value))


def sync(fd):
    emit(fd, EV_SYN, 0, 0)


def press(kbd, mouse, action):
    _, kind, codes = ACTIONS.get(action, ACTIONS["none"])
    if kind == "none":
        return
    if kind == "mouse":
        for c in codes:
            emit(mouse, EV_KEY, c, 1)
            sync(mouse)
        return
    for i, c in enumerate(codes):
        emit(kbd, EV_KEY, c, 1)
        sync(kbd)
        if len(codes) > 1:
            time.sleep(0.015)


def release(kbd, mouse, action):
    _, kind, codes = ACTIONS.get(action, ACTIONS["none"])
    if kind == "none":
        return
    if kind == "mouse":
        for c in reversed(codes):
            emit(mouse, EV_KEY, c, 0)
            sync(mouse)
        return
    for c in reversed(codes):
        emit(kbd, EV_KEY, c, 0)
        sync(kbd)
        if len(codes) > 1:
            time.sleep(0.010)


def main():
    while True:
        dev = find_event()
        if dev:
            break
        time.sleep(1.0)
    log("stylus device: %s" % dev)

    kbd = make_uinput("muyu pen keys kbd", KEYBOARD_CODES)
    mouse = make_uinput("muyu pen keys mouse", MOUSE_CODES)
    time.sleep(0.4)

    try:
        ev = open(dev, "rb", buffering=0)
    except OSError as e:
        log("cannot open %s: %s" % (dev, e))
        sys.exit(1)

    held = {}  # btn key name -> action currently held
    log("started, conf=%s" % CONF)
    try:
        while True:
            data = ev.read(24)
            if not data or len(data) < 24:
                if not data:
                    time.sleep(0.2)
                continue
            _sec, _usec, ev_type, code, value = struct.unpack("llHHi", data)
            if ev_type != EV_KEY or code not in BTN_KEYS:
                continue
            name = BTN_KEYS[code]
            if value == 1:
                conf = read_conf()
                action = conf.get(name, DEFAULT.get(name, "none"))
                if name in held:
                    release(kbd, mouse, held[name])
                held[name] = action
                press(kbd, mouse, action)
                log("%s down -> %s" % (name, action))
            elif value == 0:
                action = held.pop(name, None)
                if action is not None:
                    release(kbd, mouse, action)
                    log("%s up -> %s" % (name, action))
    except KeyboardInterrupt:
        pass
    finally:
        for action in held.values():
            release(kbd, mouse, action)
        try:
            ev.close()
        except Exception:
            pass
        for fd in (kbd, mouse):
            try:
                fcntl.ioctl(fd, UI_DEV_DESTROY)
                os.close(fd)
            except Exception:
                pass


if __name__ == "__main__":
    main()

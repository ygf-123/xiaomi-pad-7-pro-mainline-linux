#!/usr/bin/env python3
"""Xiaomi Focus Pen UI daemon (KDE Plasma Wayland, runs as ygf).

1. StatusNotifierItem tray icon (Status=Passive -> hidden tray area) showing the
   pen battery level, charging state and tooltip.
2. Watches /run/muyu-pen-charger.json for the magnetic attach edge (attached
   false->true) and shows the small top-center popup (muyu-pen-popup.py) with
   battery percentage + "正在充电".

Manual test trigger: touch /run/user/1000/muyu-pen-popup-now
"""
import json
import os
import subprocess
import time

import dbus
import dbus.service
import dbus.mainloop.glib
from gi.repository import GLib
from PIL import Image, ImageDraw

STATE_FILE = "/run/muyu-pen-charger.json"
POPUP_BIN = "/usr/local/bin/muyu-pen-popup.py"
POPUP_TRIGGER = "/run/user/1000/muyu-pen-popup-now"
LOG = "/tmp/muyu-pen-ui.log"
SERVICE = "org.kde.muyu.PenTray"
SNI_PATH = "/StatusNotifierItem"
ICON_SIZE = 64

DIGITS = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"),
    "7": ("111", "001", "001", "001", "001"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "111"),
}


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except OSError:
        pass


def draw_text(d, text, cx, cy, scale, color):
    glyphs = [DIGITS.get(ch) for ch in text]
    total_w = 0
    for i, g in enumerate(glyphs):
        w = 3 * scale if g else 2 * scale
        total_w += w + (scale if i < len(glyphs) - 1 else 0)
    x0 = cx - total_w // 2
    for g in glyphs:
        if g is None:  # '-'
            d.rectangle((x0, cy - scale // 2, x0 + 2 * scale, cy + scale // 2), fill=color)
            x0 += 3 * scale
        else:
            for ry, row in enumerate(g):
                for rx, ch in enumerate(row):
                    if ch == "1":
                        d.rectangle((x0 + rx * scale, cy - 7 * scale + ry * scale,
                                     x0 + rx * scale + scale - 1, cy - 7 * scale + ry * scale + scale - 1),
                                    fill=color)
            x0 += 3 * scale
        x0 += scale


def tray_icon(soc, charging, done):
    """Return (w, h, big-endian ARGB bytes) for the SNI IconPixmap."""
    s = ICON_SIZE
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    light = (240, 240, 240, 255)
    white = (255, 255, 255, 255)
    # battery body + cap (light outline for the dark Plasma panel)
    d.rounded_rectangle((3, 16, 55, 47), radius=6, outline=light, width=3)
    d.rounded_rectangle((56, 24, 62, 39), radius=2, fill=light)
    if 0 <= soc <= 100:
        inner_x0, inner_y0, inner_x1, inner_y1 = 7, 20, 51, 43
        fill_w = int((inner_x1 - inner_x0) * soc / 100.0)
        if soc < 20:
            color = (229, 57, 53, 255)
        elif charging:
            color = (76, 175, 80, 255)
        else:
            color = (66, 133, 244, 255)
        if fill_w > 0:
            d.rounded_rectangle((inner_x0, inner_y0, inner_x0 + max(3, fill_w), inner_y1),
                                radius=3, fill=color)
        draw_text(d, str(soc), 29, 45, 3, white)
    else:
        draw_text(d, "--", 29, 45, 3, white)
    rgba = img.tobytes("raw", "RGBA")
    out = bytearray(len(rgba))
    out[0::4] = rgba[3::4]
    out[1::4] = rgba[0::4]
    out[2::4] = rgba[1::4]
    out[3::4] = rgba[2::4]
    return s, s, bytes(out)


def state_text(soc, charging, done):
    if 0 <= soc <= 100:
        lvl = f"{soc}%"
    else:
        lvl = "电量未知"
    if charging:
        st = "正在充电"
    elif done:
        st = "已充满"
    else:
        st = "未在充电"
    return lvl, st


class PenTray(dbus.service.Object):
    def __init__(self, bus_name):
        super().__init__(bus_name, SNI_PATH)
        self._pix = tray_icon(-1, False, False)
        self._lvl = "电量未知"
        self._st = "未在充电"

    def update(self, soc, charging, done):
        self._pix = tray_icon(soc, charging, done)
        self._lvl, self._st = state_text(soc, charging, done)
        self.NewIcon()
        self.NewToolTip()

    def _props(self):
        w, h, bgra = self._pix
        iconpix = dbus.Array(
            [dbus.Struct((dbus.Int32(w), dbus.Int32(h), dbus.ByteArray(bgra)), signature="iiay")],
            signature="(iiay)", variant_level=1)
        empty_pix = dbus.Array([], signature="(iiay)", variant_level=1)
        tip = dbus.Struct(
            (dbus.String(""), dbus.Array([], signature="(iiay)"),
             dbus.String("焦点触控笔"), dbus.String(f"{self._lvl} · {self._st}")),
            signature="sa(iiay)ss", variant_level=1)
        return dbus.Dictionary({
            "Category": dbus.String("SystemServices", variant_level=1),
            "Id": dbus.String("muyu-pen", variant_level=1),
            "Title": dbus.String("焦点触控笔", variant_level=1),
            "Status": dbus.String("Passive", variant_level=1),
            "WindowId": dbus.Int32(0, variant_level=1),
            "IconName": dbus.String("", variant_level=1),
            "IconPixmap": iconpix,
            "OverlayIconName": dbus.String("", variant_level=1),
            "OverlayIconPixmap": empty_pix,
            "AttentionIconName": dbus.String("", variant_level=1),
            "AttentionIconPixmap": empty_pix,
            "AttentionMovieName": dbus.String("", variant_level=1),
            "ToolTip": tip,
            "ItemIsMenu": dbus.Boolean(False, variant_level=1),
        }, signature="sv")

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v")
    def Get(self, interface, prop):
        props = self._props()
        if prop not in props:
            raise dbus.exceptions.DBusException(
                "org.freedesktop.DBus.Error.InvalidArgs", "Unknown property " + str(prop))
        return props[prop]

    @dbus.service.method("org.freedesktop.DBus.Properties", in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        return self._props()

    @dbus.service.method("org.kde.StatusNotifierItem", in_signature="ii", out_signature="")
    def Activate(self, x, y):
        self._on_activate()

    @dbus.service.method("org.kde.StatusNotifierItem", in_signature="ii", out_signature="")
    def SecondaryActivate(self, x, y):
        pass

    @dbus.service.method("org.kde.StatusNotifierItem", in_signature="ii", out_signature="")
    def ContextMenu(self, x, y):
        pass

    @dbus.service.method("org.kde.StatusNotifierItem", in_signature="is", out_signature="")
    def Scroll(self, delta, orientation):
        pass

    @dbus.service.signal("org.kde.StatusNotifierItem", signature="")
    def NewIcon(self):
        pass

    @dbus.service.signal("org.kde.StatusNotifierItem", signature="")
    def NewToolTip(self):
        pass

    @dbus.service.signal("org.kde.StatusNotifierItem", signature="s")
    def NewStatus(self, status):
        pass

    @dbus.service.signal("org.kde.StatusNotifierItem", signature="")
    def NewTitle(self):
        pass

    def _on_activate(self):
        global ON_ACTIVATE
        if ON_ACTIVATE:
            ON_ACTIVATE()


ON_ACTIVATE = None


class PenUi:
    def __init__(self, bus):
        self.bus = bus
        self.tray = None
        self.last_key = None
        self.prev_attached = None
        self.prev_charging = False
        self.popup_pending = 0.0
        self.popup_proc = None
        self.registered = False

    def read_state(self):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def register(self):
        try:
            watcher = self.bus.get_object("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher")
            iface = dbus.Interface(watcher, "org.kde.StatusNotifierWatcher")
            iface.RegisterStatusNotifierItem(SERVICE)
            if not self.registered:
                log("registered StatusNotifierItem")
            self.registered = True
            return False
        except Exception as e:
            log(f"register retry: {e}")
            return True

    def on_name_owner_changed(self, name, old, new):
        if str(name) == "org.kde.StatusNotifierWatcher" and new:
            self.registered = False
            GLib.timeout_add(600, self.register)

    def show_popup(self, soc, charging, done):
        if done:
            charging = False
        args = ["/usr/bin/python3", POPUP_BIN,
                f"--soc={soc}",
                f"--charging={1 if charging else 0}",
                f"--done={1 if done else 0}"]
        try:
            if self.popup_proc is not None and self.popup_proc.poll() is None:
                self.popup_proc.terminate()
            self.popup_proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                                               stderr=subprocess.DEVNULL)
            log(f"popup soc={soc} charging={charging} done={done}")
        except Exception as e:
            log(f"popup failed: {e!r}")

    def tick(self):
        st = self.read_state()
        if st is not None:
            try:
                soc = int(st.get("pen_soc", -1))
            except (TypeError, ValueError):
                soc = -1
            if not (0 <= soc <= 100):
                soc = -1
            charging = bool(st.get("charging", False))
            done = bool(st.get("charge_done", False))
            attached = bool(st.get("attached", False))
        else:
            soc, charging, done, attached = -1, False, False, False

        key = (soc, charging, done)
        if key != self.last_key:
            self.last_key = key
            if self.tray is not None:
                self.tray.update(soc, charging, done)
            log(f"state soc={soc} charging={charging} done={done}")

        if os.path.exists(POPUP_TRIGGER):
            try:
                os.unlink(POPUP_TRIGGER)
            except OSError:
                pass
            self.popup_pending = time.time() + 0.05

        now = time.time()
        if self.prev_attached is not None and attached and not self.prev_attached:
            log("attach edge detected")
            if not charging and not self.popup_pending:
                self.popup_pending = now + 3.0
        if charging and not self.prev_charging:
            log("charging edge detected")
            if not self.popup_pending:
                self.popup_pending = now + 2.5
        self.prev_attached = attached
        self.prev_charging = charging

        if self.popup_pending:
            if (0 <= soc <= 100) or now >= self.popup_pending:
                self.show_popup(soc, charging, done)
                self.popup_pending = 0.0
        return True


def main():
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    try:
        bus_name = dbus.service.BusName(SERVICE, bus, do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        log("already running, exit")
        return
    tray = PenTray(bus_name)
    ui = PenUi(bus)
    ui.tray = tray

    def on_activate():
        st = ui.read_state() or {}
        soc = st.get("pen_soc", -1)
        try:
            soc = int(soc)
        except (TypeError, ValueError):
            soc = -1
        ui.show_popup(soc if 0 <= soc <= 100 else -1,
                      bool(st.get("charging", False)), bool(st.get("charge_done", False)))

    global ON_ACTIVATE
    ON_ACTIVATE = on_activate

    bus.add_signal_receiver(ui.on_name_owner_changed, signal_name="NameOwnerChanged",
                            dbus_interface="org.freedesktop.DBus",
                            arg0="org.kde.StatusNotifierWatcher")
    GLib.timeout_add(500, ui.register)
    GLib.timeout_add(500, ui.tick)
    log("pen-ui started")
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()

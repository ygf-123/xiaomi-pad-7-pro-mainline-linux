#!/usr/bin/env python3
"""Muyu power settings (GTK3, KDE Plasma Wayland).

Small touch-friendly settings window to control what KDE's Power Management
page cannot:
  - how many minutes after the screen blanks (no input) the tablet enters
    real s2idle sleep (0 = never)
  - whether the session is locked right before entering sleep, so waking up
    lands on the lock screen

Changes are written immediately to ~/.config/muyu-power.conf, which
pwrkey-daemon.py re-reads every loop iteration.
"""
import os

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

APP_ID = "muyu-power-settings"
CONF = os.path.join(os.path.expanduser("~"), ".config", "muyu-power.conf")
RUN_OVERRIDE = "/run/muyu-auto-suspend-sec"
DEFAULT_MINUTES = 5
DEFAULT_LOCK = True
MAX_MINUTES = 240
PRESETS = (5, 10, 15, 30, 60)

CSS = b"""
window { background-color: #f7f8fa; }
label { color: #1f2328; }
.section { font-size: 17px; font-weight: 700; }
.hint { font-size: 12px; color: #6a7078; }
.rowlabel { font-size: 14px; }
.value-note { font-size: 13px; color: #2e7d32; font-weight: 600; }
.warn { font-size: 12px; color: #8a5a00; background-color: #fff4d6;
        border-radius: 8px; padding: 8px 10px; }
button { padding: 6px 18px; }
button.pm { min-width: 56px; min-height: 44px; padding: 2px 12px;
            font-size: 24px; font-weight: 700; }
button.preset { min-width: 52px; min-height: 38px; padding: 2px 10px;
                font-size: 15px; }
.bigval { font-size: 26px; font-weight: 700; min-width: 96px; }
"""


def read_conf():
    minutes = DEFAULT_MINUTES
    lock = DEFAULT_LOCK
    try:
        with open(CONF, encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line[0] in "#;[" or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if key == "auto_suspend_minutes":
                    try:
                        minutes = max(0, min(MAX_MINUTES, int(val)))
                    except ValueError:
                        pass
                elif key == "lock_on_suspend":
                    lock = val.lower() in ("1", "true", "yes", "on")
    except Exception:
        pass
    return minutes, lock


def write_conf(minutes, lock):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    tmp = CONF + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("# muyu power settings (edited by muyu-power-settings.py)\n")
        f.write("# Minutes after screen blank before entering s2idle; 0 disables auto suspend.\n")
        f.write("auto_suspend_minutes=%d\n" % minutes)
        f.write("# Lock the session right before auto suspend so wake-up requires the password.\n")
        f.write("lock_on_suspend=%s\n" % ("true" if lock else "false"))
    os.replace(tmp, CONF)


class PowerSettings(Gtk.Window):
    def __init__(self):
        super().__init__(title="睡眠设置")
        self.set_wmclass(APP_ID, APP_ID)
        self.set_default_size(480, -1)
        self.set_resizable(False)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("destroy", Gtk.main_quit)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.minutes, lock = read_conf()
        self._saved_timer = None

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_start(24)
        outer.set_margin_end(24)
        outer.set_margin_top(20)
        outer.set_margin_bottom(18)
        self.add(outer)

        title = Gtk.Label(label="熄屏后自动睡眠")
        title.set_xalign(0)
        title.get_style_context().add_class("section")
        outer.pack_start(title, False, False, 0)

        desc = Gtk.Label(label=(
            "无操作 1 分钟后先熄屏（触摸可亮屏）。\n"
            "熄屏后仍无操作达到设定时间，进入深度睡眠（省电，按电源键唤醒）。"))
        desc.set_xalign(0)
        desc.set_line_wrap(True)
        desc.set_max_width_chars(38)
        desc.get_style_context().add_class("hint")
        outer.pack_start(desc, False, False, 0)

        # 大号 - / + 按钮（触摸屏上比 GtkSpinButton 的小箭头可靠）
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lbl1 = Gtk.Label(label="熄屏后")
        lbl1.get_style_context().add_class("rowlabel")
        row.pack_start(lbl1, False, False, 0)

        self.minus_btn = Gtk.Button(label="−")
        self.minus_btn.get_style_context().add_class("pm")
        self.minus_btn.connect("clicked", lambda *_: self._step(-1))
        row.pack_start(self.minus_btn, False, False, 0)

        self.value_lbl = Gtk.Label(label="")
        self.value_lbl.get_style_context().add_class("bigval")
        row.pack_start(self.value_lbl, False, False, 0)

        self.plus_btn = Gtk.Button(label="+")
        self.plus_btn.get_style_context().add_class("pm")
        self.plus_btn.connect("clicked", lambda *_: self._step(1))
        row.pack_start(self.plus_btn, False, False, 0)

        lbl2 = Gtk.Label(label="分钟进入睡眠")
        lbl2.get_style_context().add_class("rowlabel")
        row.pack_start(lbl2, False, False, 0)
        outer.pack_start(row, False, False, 0)

        # 快捷档位
        preset_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        plbl = Gtk.Label(label="快捷：")
        plbl.get_style_context().add_class("rowlabel")
        preset_row.pack_start(plbl, False, False, 0)
        for m in PRESETS:
            b = Gtk.Button(label="%d 分钟" % m)
            b.get_style_context().add_class("preset")
            b.connect("clicked", lambda _b, v=m: self._set_minutes(v))
            preset_row.pack_start(b, False, False, 0)
        b0 = Gtk.Button(label="不睡眠")
        b0.get_style_context().add_class("preset")
        b0.connect("clicked", lambda *_: self._set_minutes(0))
        preset_row.pack_start(b0, False, False, 0)
        outer.pack_start(preset_row, False, False, 0)

        self.note = Gtk.Label()
        self.note.set_xalign(0)
        self.note.get_style_context().add_class("value-note")
        outer.pack_start(self.note, False, False, 0)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        outer.pack_start(sep, False, False, 2)

        self.lock_check = Gtk.CheckButton(label="进入睡眠前自动锁屏")
        self.lock_check.set_active(lock)
        self.lock_check.connect("toggled", self._on_lock_toggled)
        outer.pack_start(self.lock_check, False, False, 0)

        lock_hint = Gtk.Label(label="开启后，自动睡眠前会先锁定屏幕，唤醒后需要输入密码解锁。")
        lock_hint.set_xalign(0)
        lock_hint.set_line_wrap(True)
        lock_hint.set_max_width_chars(38)
        lock_hint.set_margin_start(26)
        lock_hint.get_style_context().add_class("hint")
        outer.pack_start(lock_hint, False, False, 0)

        # Temporary override notice (seconds file used for tests).
        if os.path.exists(RUN_OVERRIDE):
            try:
                sec = open(RUN_OVERRIDE).read().strip()
            except Exception:
                sec = "?"
            warn = Gtk.Label(label=(
                "注意：当前有临时覆盖生效（/run/muyu-auto-suspend-sec = %s 秒），"
                "会暂时忽略这里的设置；重启或删除该文件后以本页设置为准。" % sec))
            warn.set_xalign(0)
            warn.set_line_wrap(True)
            warn.set_max_width_chars(52)
            warn.get_style_context().add_class("warn")
            outer.pack_start(warn, False, False, 0)

        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.saved = Gtk.Label(label="")
        self.saved.set_xalign(0)
        self.saved.get_style_context().add_class("hint")
        bottom.pack_start(self.saved, True, True, 0)
        close_btn = Gtk.Button(label="关闭")
        close_btn.connect("clicked", lambda *_: self.close())
        bottom.pack_end(close_btn, False, False, 0)
        outer.pack_start(bottom, False, False, 4)

        self._refresh_ui()

    # ---- state helpers ----
    def _refresh_ui(self):
        m = self.minutes
        self.value_lbl.set_text("%d" % m)
        if m == 0:
            self.note.set_text("当前：不会自动进入睡眠")
        else:
            self.note.set_text("当前：熄屏后 %d 分钟进入深度睡眠" % m)
        self.minus_btn.set_sensitive(m > 0)
        self.plus_btn.set_sensitive(m < MAX_MINUTES)

    def _step(self, delta):
        self._set_minutes(self.minutes + delta)

    def _set_minutes(self, value):
        value = max(0, min(MAX_MINUTES, int(round(value))))
        self.minutes = value
        self._refresh_ui()
        self._save()

    def _on_lock_toggled(self, _btn):
        self._save()

    def _save(self):
        lock = bool(self.lock_check.get_active())
        try:
            write_conf(self.minutes, lock)
        except Exception as e:
            self.saved.set_text("保存失败：%s" % e)
            return
        self.saved.set_text("已保存，立即生效")
        if self._saved_timer is not None:
            GLib.source_remove(self._saved_timer)
        self._saved_timer = GLib.timeout_add_seconds(1.6, self._clear_saved)

    def _clear_saved(self):
        self.saved.set_text("")
        self._saved_timer = None
        return False


def main():
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("睡眠设置")
    win = PowerSettings()
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Muyu pen button settings (GTK3, KDE Plasma Wayland).

Touch-friendly settings window for the three Xiaomi Focus Pen side buttons
(BTN_STYLUS / BTN_STYLUS2 / BTN_STYLUS3). Each button can be mapped to a
keyboard key, a key combo or a mouse click.

Changes are written immediately to ~/.config/muyu-pen-keys.conf, which
muyu-pen-keys.service re-reads on every button event (no restart needed).
"""
import os

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

APP_ID = "muyu-pen-keys-settings"
CONF = os.path.join(os.path.expanduser("~"), ".config", "muyu-pen-keys.conf")

# Keep in sync with muyu-pen-keys.py
KEY_NAMES = ("key1", "key2", "key3")
DEFAULT = {"key1": "pageup", "key2": "pagedown", "key3": "esc"}
ACTION_LABELS = [
    ("none", "无操作"),
    ("pageup", "上一页 (PageUp)"),
    ("pagedown", "下一页 (PageDown)"),
    ("esc", "返回 / 取消 (Esc)"),
    ("home", "文档开头 (Home)"),
    ("end", "文档末尾 (End)"),
    ("space", "空格 / 翻页 (Space)"),
    ("backspace", "退格 (Backspace)"),
    ("enter", "回车 (Enter)"),
    ("volup", "音量 +"),
    ("voldown", "音量 −"),
    ("mute", "静音"),
    ("playpause", "播放 / 暂停"),
    ("print", "截图 (Print)"),
    ("launcher", "应用启动器 (Meta)"),
    ("lockscreen", "锁屏 (Meta+L)"),
    ("alttab", "切换窗口 (Alt+Tab)"),
    ("altleft", "浏览器后退 (Alt+←)"),
    ("altright", "浏览器前进 (Alt+→)"),
    ("rightclick", "鼠标右键"),
    ("middleclick", "鼠标中键"),
    ("leftclick", "鼠标左键"),
]
ROW_LABELS = {
    "key1": "上键",
    "key2": "中键",
    "key3": "第三键",
}

CSS = b"""
window { background-color: #f7f8fa; }
label { color: #1f2328; }
.section { font-size: 17px; font-weight: 700; }
.hint { font-size: 12px; color: #6a7078; }
.rowlabel { font-size: 15px; font-weight: 600; }
.value-note { font-size: 13px; color: #2e7d32; font-weight: 600; }
button { padding: 6px 18px; }
combobox button { min-height: 44px; padding: 4px 12px; font-size: 15px; }
combobox arrow { min-width: 20px; min-height: 20px; }
"""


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
                if k in KEY_NAMES and any(a == v for a, _ in ACTION_LABELS):
                    conf[k] = v
    except OSError:
        pass
    return conf


def write_conf(conf):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    tmp = CONF + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("# muyu pen keys (edited by muyu-pen-keys-settings.py)\n")
        f.write("# key1 = BTN_STYLUS (BLE 0x4e), key2 = BTN_STYLUS2 (0x4b), key3 = BTN_STYLUS3 (0x6e)\n")
        for name in KEY_NAMES:
            f.write("%s=%s\n" % (name, conf.get(name, DEFAULT[name])))
    os.replace(tmp, CONF)


class PenKeysSettings(Gtk.Window):
    def __init__(self):
        super().__init__(title="笔键设置")
        self.set_wmclass(APP_ID, APP_ID)
        self.set_default_size(500, -1)
        self.set_resizable(False)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("destroy", Gtk.main_quit)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.conf = read_conf()
        self._building = True

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_start(24)
        outer.set_margin_end(24)
        outer.set_margin_top(20)
        outer.set_margin_bottom(18)
        self.add(outer)

        title = Gtk.Label(label="焦点笔按键")
        title.set_xalign(0)
        title.get_style_context().add_class("section")
        outer.pack_start(title, False, False, 0)

        desc = Gtk.Label(label=(
            "为笔上的三个按键分别指定动作。选择后立即生效，无需重启。"))
        desc.set_xalign(0)
        desc.set_line_wrap(True)
        desc.set_max_width_chars(40)
        desc.get_style_context().add_class("hint")
        outer.pack_start(desc, False, False, 0)

        self.combos = {}
        for name in KEY_NAMES:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            lbl = Gtk.Label(label=ROW_LABELS[name])
            lbl.set_xalign(0)
            lbl.set_size_request(76, -1)
            lbl.get_style_context().add_class("rowlabel")
            row.pack_start(lbl, False, False, 0)

            combo = Gtk.ComboBoxText()
            for action, label in ACTION_LABELS:
                combo.append(action, label)
            combo.set_active_id(self.conf.get(name, DEFAULT[name]))
            combo.set_hexpand(True)
            combo.connect("changed", self._on_changed, name)
            self.combos[name] = combo
            row.pack_start(combo, True, True, 0)
            outer.pack_start(row, False, False, 0)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        outer.pack_start(sep, False, False, 2)

        tip = Gtk.Label(label=(
            "提示：\n"
            "• 笔需要在屏幕上方 1～2 厘米悬停时按侧键才会生效（笔离开屏幕时不发送按键）。\n"
            "• 在 Krita 等绘图软件里，笔键原本的橡皮擦 / 右键功能仍然保留。"))
        tip.set_xalign(0)
        tip.set_line_wrap(True)
        tip.set_max_width_chars(48)
        tip.get_style_context().add_class("hint")
        outer.pack_start(tip, False, False, 0)

        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.saved = Gtk.Label(label="")
        self.saved.set_xalign(0)
        self.saved.get_style_context().add_class("value-note")
        bottom.pack_start(self.saved, True, True, 0)
        close_btn = Gtk.Button(label="关闭")
        close_btn.connect("clicked", lambda *_: self.close())
        bottom.pack_end(close_btn, False, False, 0)
        outer.pack_start(bottom, False, False, 4)

        self._building = False

    def _on_changed(self, combo, name):
        if self._building:
            return
        action = combo.get_active_id() or "none"
        self.conf[name] = action
        try:
            write_conf(self.conf)
        except Exception as e:
            self.saved.set_text("保存失败：%s" % e)
            return
        self.saved.set_text("已保存，立即生效：%s → %s" % (
            ROW_LABELS[name], dict(ACTION_LABELS).get(action, action)))


if __name__ == "__main__":
    win = PenKeysSettings()
    win.show_all()
    Gtk.main()

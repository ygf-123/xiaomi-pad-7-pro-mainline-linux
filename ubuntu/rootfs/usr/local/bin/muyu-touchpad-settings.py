#!/usr/bin/env python3
"""Muyu keyboard touchpad settings (GTK3, KDE Plasma Wayland).

Touch-friendly settings window for muyu-touchpad.py:
  - single / double / long press, 2/3/4-finger taps
  - 2-finger scroll or custom 2/3/4-finger directional swipes
  - pointer speed, scroll speed, tap tolerance, natural scroll

Changes are written immediately to /home/ygf/.config/muyu-touchpad.conf;
the daemon re-reads it on the next gesture (no restart needed).
"""
import os
import subprocess
import sys

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

APP_ID = "muyu-touchpad-settings"
CONF = "/home/ygf/.config/muyu-touchpad.conf"

# Keep in sync with muyu-touchpad.py ACTIONS
ACTION_LABELS = [
    ("none", "无操作"),
    ("leftclick", "鼠标左键 / 确定"),
    ("rightclick", "鼠标右键 / 菜单"),
    ("middleclick", "鼠标中键"),
    ("doubleclick", "双击左键"),
    ("esc", "返回 / 取消 (Esc)"),
    ("enter", "回车 / 确定 (Enter)"),
    ("space", "空格 (Space)"),
    ("tab", "Tab"),
    ("backspace", "退格 (Backspace)"),
    ("home", "主页 (Home)"),
    ("end", "末尾 (End)"),
    ("pageup", "上一页 (PageUp)"),
    ("pagedown", "下一页 (PageDown)"),
    ("back", "返回 (Back)"),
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
    ("closewin", "关闭窗口 (Alt+F4)"),
    ("workspaceleft", "切换工作区 ← (Ctrl+Alt+←)"),
    ("workspaceright", "切换工作区 → (Ctrl+Alt+→)"),
]
ACTION_IDS = {a for a, _ in ACTION_LABELS}

SWIPE2_MODES = [
    ("scroll", "双指滚动（默认）"),
    ("direction", "按方向自定义（上/下/左/右）"),
    ("leftclick", "统一：鼠标左键"),
    ("rightclick", "统一：鼠标右键"),
    ("none", "统一：无操作"),
]

PRESS_MODES = [
    ("follow", "跟随手指数（1指左键 / 2指右键 / 3指中键）"),
] + ACTION_LABELS

DEFAULT = {
    "single_tap": "leftclick",
    "double_tap": "none",
    "long_press": "rightclick",
    "two_finger_tap": "rightclick",
    "three_finger_tap": "middleclick",
    "four_finger_tap": "none",
    "press": "follow",
    "two_finger_swipe": "scroll",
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
    "tap_threshold": "80",
    "swipe_threshold": "140",
    "double_tap_ms": "260",
    "long_press_ms": "550",
}

COMBO_ROWS = [
    # (key, label, options)
    ("single_tap", "单指单击（轻点）", ACTION_LABELS),
    ("double_tap", "单指双击", ACTION_LABELS),
    ("long_press", "单指长按", ACTION_LABELS),
    ("two_finger_tap", "双指单击", ACTION_LABELS),
    ("three_finger_tap", "三指单击", ACTION_LABELS),
    ("four_finger_tap", "四指单击", ACTION_LABELS),
    ("press", "物理按下触控板", PRESS_MODES),
    ("two_finger_swipe", "双指滑动方式", SWIPE2_MODES),
    ("two_finger_swipe_up", "双指上滑", ACTION_LABELS),
    ("two_finger_swipe_down", "双指下滑", ACTION_LABELS),
    ("two_finger_swipe_left", "双指左滑", ACTION_LABELS),
    ("two_finger_swipe_right", "双指右滑", ACTION_LABELS),
    ("three_finger_swipe_up", "三指上滑", ACTION_LABELS),
    ("three_finger_swipe_down", "三指下滑", ACTION_LABELS),
    ("three_finger_swipe_left", "三指左滑", ACTION_LABELS),
    ("three_finger_swipe_right", "三指右滑", ACTION_LABELS),
    ("four_finger_swipe_up", "四指上滑", ACTION_LABELS),
    ("four_finger_swipe_down", "四指下滑", ACTION_LABELS),
    ("four_finger_swipe_left", "四指左滑", ACTION_LABELS),
    ("four_finger_swipe_right", "四指右滑", ACTION_LABELS),
]

CSS = b"""
window { background-color: #f7f8fa; }
label { color: #1f2328; }
.section { font-size: 16px; font-weight: 700; }
.hint { font-size: 12px; color: #6a7078; }
.rowlabel { font-size: 14px; font-weight: 600; }
.value-note { font-size: 12px; color: #2e7d32; font-weight: 600; }
.warn { font-size: 12px; color: #8a5a00; background-color: #fff4d6;
        border-radius: 8px; padding: 6px 10px; }
button { padding: 6px 16px; min-height: 40px; font-size: 14px; }
combobox button { min-height: 42px; padding: 4px 10px; font-size: 14px; }
combobox arrow { min-width: 18px; min-height: 18px; }
notebook tab label { font-size: 14px; padding: 6px 10px; }
scale { min-height: 36px; }
"""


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


def write_conf(conf):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    tmp = CONF + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("# muyu touchpad (edited by muyu-touchpad-settings.py)\n")
        for k in DEFAULT:
            f.write("%s=%s\n" % (k, conf.get(k, DEFAULT[k])))
    os.replace(tmp, CONF)


def daemon_running():
    try:
        out = subprocess.check_output(["pgrep", "-f", "muyu-touchpad.py"],
                                      stderr=subprocess.DEVNULL, text=True)
        return bool(out.strip())
    except Exception:
        return False


class TouchpadSettings(Gtk.Window):
    def __init__(self):
        super().__init__(title="触控板设置")
        self.set_wmclass(APP_ID, APP_ID)
        self.set_default_size(520, 620)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("destroy", Gtk.main_quit)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.conf = read_conf()
        self._building = True
        self.combos = {}
        self.scales = {}
        self.rows = {}

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        outer.set_margin_start(14)
        outer.set_margin_end(14)
        outer.set_margin_top(12)
        outer.set_margin_bottom(12)
        self.add(outer)

        title = Gtk.Label(label="物理键盘触控板")
        title.set_xalign(0)
        title.get_style_context().add_class("section")
        outer.pack_start(title, False, False, 0)

        desc = Gtk.Label(label="自定义单击、多指点击与滑动手势，修改后立即生效。")
        desc.set_xalign(0)
        desc.get_style_context().add_class("hint")
        outer.pack_start(desc, False, False, 0)

        notebook = Gtk.Notebook()
        self.notebook = notebook
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(notebook)
        outer.pack_start(scroll, True, True, 0)

        self._build_tap_page(notebook)
        self._build_swipe_page(notebook)
        self._build_tune_page(notebook)

        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.saved = Gtk.Label(label="")
        self.saved.set_xalign(0)
        self.saved.get_style_context().add_class("value-note")
        bottom.pack_start(self.saved, True, True, 0)
        reset_btn = Gtk.Button(label="恢复默认")
        reset_btn.connect("clicked", self._on_reset)
        bottom.pack_end(reset_btn, False, False, 0)
        close_btn = Gtk.Button(label="关闭")
        close_btn.connect("clicked", lambda *_: self.close())
        bottom.pack_end(close_btn, False, False, 0)
        outer.pack_start(bottom, False, False, 0)

        self._building = False
        self.refresh_status()

    def add_combo(self, parent, key, label, options):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lbl = Gtk.Label(label=label)
        lbl.set_xalign(0)
        lbl.set_size_request(140, -1)
        lbl.get_style_context().add_class("rowlabel")
        row.pack_start(lbl, False, False, 0)
        combo = Gtk.ComboBoxText()
        for action, text in options:
            combo.append(action, text)
        combo.set_active_id(self.conf.get(key, DEFAULT[key]))
        combo.set_hexpand(True)
        combo.connect("changed", self._on_combo, key)
        self.combos[key] = combo
        self.rows[key] = row
        row.pack_start(combo, True, True, 0)
        parent.pack_start(row, False, False, 3)
        return row

    def add_scale(self, parent, key, label, lo, hi, step, fmt="{:.1f}"):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label=label)
        lbl.set_xalign(0)
        lbl.get_style_context().add_class("rowlabel")
        head.pack_start(lbl, False, False, 0)
        note = Gtk.Label(label="")
        note.set_xalign(1)
        note.get_style_context().add_class("value-note")
        head.pack_end(note, False, False, 0)
        box.pack_start(head, False, False, 0)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        try:
            scale.set_value(float(self.conf.get(key, DEFAULT[key])))
        except ValueError:
            scale.set_value(float(DEFAULT[key]))
        scale.set_draw_value(False)
        scale.connect("value-changed", self._on_scale, key, note, fmt)
        note.set_label(fmt.format(scale.get_value()))
        self.scales[key] = scale
        box.pack_start(scale, False, False, 0)
        parent.pack_start(box, False, False, 6)

    def _page(self, notebook, name):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        page.set_margin_start(6)
        page.set_margin_end(6)
        page.set_margin_top(8)
        page.set_margin_bottom(8)
        lbl = Gtk.Label(label=name)
        notebook.append_page(page, lbl)
        return page

    def _build_tap_page(self, notebook):
        page = self._page(notebook, "点击")
        for key in ("single_tap", "double_tap", "long_press",
                    "two_finger_tap", "three_finger_tap", "four_finger_tap",
                    "press"):
            opts = next(o for k, _, o in COMBO_ROWS if k == key)
            lbl = next(l for k, l, _ in COMBO_ROWS if k == key)
            self.add_combo(page, key, lbl, opts)
        hint = Gtk.Label(label=(
            "提示：开启「单指双击」后，单击会等待约 0.26 秒以区分双击；"
            "若追求单击即时响应，请保持「无操作」。\n"
            "「物理按下」默认按手指数区分左/右/中键，按住单指拖动可移动指针。"))
        hint.set_xalign(0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        page.pack_start(hint, False, False, 6)

    def _build_swipe_page(self, notebook):
        page = self._page(notebook, "滑动")
        self.add_combo(page, "two_finger_swipe", "双指滑动方式", SWIPE2_MODES)
        self.two_dir_rows = []
        for key in ("two_finger_swipe_up", "two_finger_swipe_down",
                    "two_finger_swipe_left", "two_finger_swipe_right"):
            lbl = next(l for k, l, _ in COMBO_ROWS if k == key)
            self.two_dir_rows.append(self.add_combo(page, key, lbl, ACTION_LABELS))
        for key, lbl in (("three_finger_swipe_up", "三指上滑"),
                         ("three_finger_swipe_down", "三指下滑"),
                         ("three_finger_swipe_left", "三指左滑"),
                         ("three_finger_swipe_right", "三指右滑"),
                         ("four_finger_swipe_up", "四指上滑"),
                         ("four_finger_swipe_down", "四指下滑"),
                         ("four_finger_swipe_left", "四指左滑"),
                         ("four_finger_swipe_right", "四指右滑")):
            self.add_combo(page, key, lbl, ACTION_LABELS)
        self._sync_two_finger_rows()

    def _build_tune_page(self, notebook):
        page = self._page(notebook, "灵敏度")
        self.add_scale(page, "pointer_speed", "指针速度（线性，无加速）", 0.1, 2.0, 0.02)
        self.add_scale(page, "scroll_speed", "滚动速度", 0.3, 3.0, 0.1)
        self.add_scale(page, "tap_threshold", "轻点容差（越大越容易算轻点）",
                       30, 200, 10, "{:.0f}")
        self.add_scale(page, "swipe_threshold", "滑动触发距离", 60, 300, 10, "{:.0f}")
        self.add_scale(page, "double_tap_ms", "双击间隔 (ms)", 120, 500, 20, "{:.0f}")
        self.add_scale(page, "long_press_ms", "长按时间 (ms)", 250, 1200, 50, "{:.0f}")
        sw = Gtk.Switch()
        sw.set_active(self.conf.get("natural_scroll", "true").lower() in ("1", "true", "yes"))
        sw.set_halign(Gtk.Align.END)
        sw.connect("notify::active", self._on_switch, "natural_scroll")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lbl = Gtk.Label(label="自然滚动（手指与内容同向）")
        lbl.set_xalign(0)
        lbl.set_hexpand(True)
        lbl.get_style_context().add_class("rowlabel")
        row.pack_start(lbl, True, True, 0)
        row.pack_end(sw, False, False, 0)
        self.natural_switch = sw
        page.pack_start(row, False, False, 8)

        status = Gtk.Label(label="")
        status.set_xalign(0)
        status.set_line_wrap(True)
        status.get_style_context().add_class("warn")
        self.daemon_label = status
        page.pack_start(status, False, False, 8)

    def _sync_two_finger_rows(self):
        mode = self.conf.get("two_finger_swipe", "scroll")
        visible = (mode == "direction")
        for row in self.two_dir_rows:
            row.set_visible(visible)
            row.set_no_show_all(not visible)

    def refresh_status(self):
        ok = daemon_running()
        text = ("手势守护进程运行中，设置即时生效。" if ok else
                "⚠ 手势守护进程未运行：请重启 muyu-touchpad.service 后重试。")
        self.daemon_label.set_label(text)

    def _on_combo(self, combo, key):
        if self._building:
            return
        self.conf[key] = combo.get_active_id() or "none"
        if key == "two_finger_swipe":
            self._sync_two_finger_rows()
        self.commit()

    def _on_scale(self, scale, key, note, fmt):
        if self._building:
            return
        val = scale.get_value()
        note.set_label(fmt.format(val))
        self.conf[key] = str(int(val) if fmt == "{:.0f}" else round(val, 2))
        self.commit()

    def _on_switch(self, sw, _pspec, key):
        if self._building:
            return
        self.conf[key] = "true" if sw.get_active() else "false"
        self.commit()

    def _on_reset(self, *_):
        self.conf = dict(DEFAULT)
        self._building = True
        for key, combo in self.combos.items():
            combo.set_active_id(self.conf[key])
        for key, scale in self.scales.items():
            scale.set_value(float(self.conf[key]))
        self.natural_switch.set_active(DEFAULT["natural_scroll"] == "true")
        self._building = False
        self._sync_two_finger_rows()
        self.commit("已恢复默认设置")

    def commit(self, msg="已保存，立即生效"):
        write_conf(self.conf)
        self.saved.set_label(msg)


if __name__ == "__main__":
    win = TouchpadSettings()
    win.show_all()
    win._sync_two_finger_rows()
    if len(sys.argv) > 1:
        pages = {"tap": 0, "swipe": 1, "tune": 2}
        page = pages.get(sys.argv[1].lstrip("-"))
        if page is not None:
            win.notebook.set_current_page(page)
    Gtk.main()

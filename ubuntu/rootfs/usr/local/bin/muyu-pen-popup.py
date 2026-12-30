#!/usr/bin/env python3
"""Xiaomi Focus Pen attach popup (GTK3, KDE Plasma Wayland).

Small top-center card shown when the pen magnetically attaches:
pen icon + battery percentage + charging status, similar to HyperOS.
Exits automatically after ~3.2 s.
"""
import os
import sys
import tempfile

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib
from PIL import Image, ImageDraw

APP_ID = "muyu-pen-popup"
W, H = 320, 92

CSS = b"""
window { background-color: transparent; }
.card { background-color: rgba(255,255,255,0.97); border-radius: 20px; }
.title { color: #1f1f1f; font-size: 14px; font-weight: 600; }
.pct { color: #1f1f1f; font-size: 28px; font-weight: 700; }
.sub { font-size: 13px; font-weight: 500; }
.sub-charging { color: #2e7d32; }
.sub-done { color: #6a6a6a; }
"""


def make_pen_icon(path, size=64):
    scale = size / 120.0
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2 * scale, 2 * scale, size - 2 * scale, size - 2 * scale),
              fill=(226, 236, 252, 255))
    pen = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pen)
    cx, cy = size // 2, size // 2
    s = size / 120.0
    pd.rounded_rectangle((cx - 36 * s, cy - 8 * s, cx + 16 * s, cy + 8 * s),
                         radius=max(2, int(6 * s)), fill=(40, 44, 52, 255))
    pd.polygon([(cx + 16 * s, cy - 8 * s), (cx + 34 * s, cy - 2 * s),
                (cx + 34 * s, cy + 2 * s), (cx + 16 * s, cy + 8 * s)],
               fill=(90, 96, 110, 255))
    pd.polygon([(cx + 34 * s, cy - 2 * s), (cx + 44 * s, cy),
                (cx + 34 * s, cy + 2 * s)], fill=(150, 156, 168, 255))
    pd.rectangle((cx - 6 * s, cy - 8 * s, cx - 1 * s, cy + 8 * s),
                 fill=(255, 153, 0, 255))
    pen = pen.rotate(-38, resample=Image.BICUBIC, center=(cx, cy))
    img.alpha_composite(pen)
    img.save(path)


class PenPopup(Gtk.Window):
    def __init__(self, soc=-1, charging=True, done=False):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        GLib.set_prgname(APP_ID)
        self.set_title(APP_ID)
        self.set_wmclass(APP_ID, APP_ID)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_app_paintable(True)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.set_default_size(W, H)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        overlay = Gtk.Overlay()
        self.add(overlay)

        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        card.get_style_context().add_class("card")
        card.set_margin_start(4)
        card.set_margin_end(4)
        card.set_margin_top(4)
        card.set_margin_bottom(4)
        overlay.add(card)

        icon_path = os.path.join(tempfile.gettempdir(), "muyu-pen-popup-icon.png")
        if not os.path.exists(icon_path):
            make_pen_icon(icon_path)
        pen_img = Gtk.Image.new_from_file(icon_path)
        pen_img.set_size_request(64, 64)
        pen_img.set_valign(Gtk.Align.CENTER)
        pen_img.set_margin_start(10)
        card.pack_start(pen_img, False, False, 0)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.set_valign(Gtk.Align.CENTER)
        box.set_margin_end(14)
        card.pack_start(box, True, True, 0)

        title = Gtk.Label(label="小米焦点笔")
        title.set_xalign(0)
        title.get_style_context().add_class("title")
        box.pack_start(title, False, False, 0)

        pct_text = f"{soc}%" if 0 <= soc <= 100 else "--"
        pct = Gtk.Label(label=pct_text)
        pct.set_xalign(0)
        pct.get_style_context().add_class("pct")
        box.pack_start(pct, False, False, 0)

        if charging:
            sub_text, sub_cls = "正在充电", "sub-charging"
        elif done:
            sub_text, sub_cls = "已充满", "sub-done"
        else:
            sub_text, sub_cls = "未在充电", "sub-done"
        sub = Gtk.Label(label=sub_text)
        sub.set_xalign(0)
        sub.get_style_context().add_class("sub")
        sub.get_style_context().add_class(sub_cls)
        box.pack_start(sub, False, False, 0)

        self.show_all()


def main():
    soc = -1
    charging = True
    done = False
    for a in sys.argv[1:]:
        if a.startswith("--soc="):
            try:
                soc = int(a.split("=", 1)[1])
            except ValueError:
                soc = -1
        elif a.startswith("--charging="):
            charging = a.split("=", 1)[1] in ("1", "true", "True")
        elif a.startswith("--done="):
            done = a.split("=", 1)[1] in ("1", "true", "True")
    win = PenPopup(soc, charging, done)
    win.connect("destroy", Gtk.main_quit)
    GLib.timeout_add(3200, Gtk.main_quit)
    Gtk.main()


if __name__ == "__main__":
    main()

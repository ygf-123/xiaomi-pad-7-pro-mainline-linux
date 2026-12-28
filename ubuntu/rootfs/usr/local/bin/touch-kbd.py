#!/usr/bin/env python3
"""Big-key touch keyboard for muyu (KDE Wayland + Xwayland, uinput based).

Design:
- 4 large-key rows + quick Chinese punctuation strip (10 keys/row max).
- Separate letters and number/symbol pages (123 / ABC).
- Explicit 中/英 switch (Ctrl+Space -> fcitx5 pinyin), status shown in top bar.
- Long-press Backspace auto-repeat, large hit targets for 11-inch 240% desktop.
- No hide key: taskbar icon toggles show/hide via /run/user/1000/touch-kbd.sock.
"""
import os

os.environ.setdefault("DISPLAY", ":0")
os.environ["GDK_BACKEND"] = "x11"
os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")
os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
os.environ.setdefault("XMODIFIERS", "@im=fcitx")

import struct
import fcntl
import subprocess
import threading
import time
import select
import re
import socket

MANUAL_SHOW_FLAG = '/run/user/1000/touch-kbd-manual-show'
USER_HIDE_FLAG = '/run/user/1000/touch-kbd-user-hide'

# Single-instance guard must run BEFORE importing GI/setup_uinput: otherwise every
# duplicate spawn registers a throwaway MUYU-TouchKBD2 uinput device before exiting.
_lock_fd = open('/run/user/1000/touch-kbd.lock', 'w')
try:
    fcntl.flock(_lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    os._exit(0)

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('GdkX11', '4.0')
from gi.repository import Gtk, Gdk, GdkX11, GLib
from Xlib import display, X, Xatom

UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_DEV_SETUP = 0x405C5503
UI_DEV_CREATE = 0x5501
EV_KEY, EV_SYN, SYN_REPORT = 1, 0, 0

CHARMAP = {}
for i, ch in enumerate('1234567890'):
    CHARMAP[ch] = (2 + i, False)
for ch, s in zip('1234567890', '!@#$%^&*()'):
    CHARMAP[s] = (CHARMAP[ch][0], True)
CHARMAP.update({
    '-': (12, False), '_': (12, True), '=': (13, False), '+': (13, True),
    '[': (26, False), '{': (26, True), ']': (27, False), '}': (27, True),
    ';': (39, False), ':': (39, True), "'": (40, False), '"': (40, True),
    '`': (41, False), '~': (41, True), '\\': (43, False), '|': (43, True),
    ',': (51, False), '<': (51, True), '.': (52, False), '>': (52, True),
    '/': (53, False), '?': (53, True), ' ': (57, False),
})
for i, ch in enumerate('qwertyuiop'):
    CHARMAP[ch] = (16 + i, False)
    CHARMAP[ch.upper()] = (16 + i, True)
for i, ch in enumerate('asdfghjkl'):
    CHARMAP[ch] = (30 + i, False)
    CHARMAP[ch.upper()] = (30 + i, True)
for i, ch in enumerate('zxcvbnm'):
    CHARMAP[ch] = (44 + i, False)
    CHARMAP[ch.upper()] = (44 + i, True)

SPECIAL = {
    'BKSP': (14, '⌫ 退格'), 'ENTER': (28, '↵ 回车'),
    'CTRL': (29, 'Ctrl'), 'ALT': (56, 'Alt'),
    'SPACE': (57, '空格'),
    'LEFT': (105, '←'), 'RIGHT': (106, '→'),
    'UP': (103, '↑'), 'DOWN': (108, '↓'),
    'DEL': (111, 'Del'),
}

# Quick punctuation: label -> (ascii char, shift) so fcitx5 punctuation converts in Chinese mode
PUNCT = [
    ('，', ',', False), ('。', '.', False), ('！', '1', True), ('？', '/', True),
    ('：', ';', True), ('；', ';', False), ('（', '9', True), ('）', '0', True),
]
PUNCT_MAP = {('P%d' % i): (ch, sh) for i, (_, ch, sh) in enumerate(PUNCT)}
PUNCT_LABEL = {('P%d' % i): label for i, (label, _, _) in enumerate(PUNCT)}

LETTER_ROWS = [
    [(c, 1.0) for c in 'qwertyuiop'],
    [(c, 1.0) for c in 'asdfghjkl'],
    [('SHIFT', 1.35)] + [(c, 1.0) for c in 'zxcvbnm'] + [('BKSP', 1.45)],
    [('123', 1.5), ('IMTOGGLE', 2.0), ('SPACE', 4.0), ('LEFT', 1.15), ('RIGHT', 1.15), ('ENTER', 2.1)],
]

SYMBOL_ROWS = [
    [(c, 1.0) for c in '1234567890'],
    [('@', 1), ('#', 1), ('$', 1), ('%', 1), ('&', 1), ('*', 1), ('-', 1), ('_', 1), ('=', 1), ('+', 1)],
    [('(', 1), (')', 1), ('[', 1), (']', 1), ('{', 1), ('}', 1), (';', 1), (':', 1), ("'", 1), ('"', 1)],
    [('ABC', 1.7), (',', 1.2), ('.', 1.2), ('SPACE', 3.0), ('/', 1.1), ('?', 1.1), ('BKSP', 1.6), ('ENTER', 1.9)],
]

ROOT_W, ROOT_H = 3200, 2136
try:
    _xd0 = display.Display(os.environ["DISPLAY"])
    _g = _xd0.screen().root.get_geometry()
    ROOT_W, ROOT_H = _g.width, _g.height
    _xd0.close()
except Exception:
    pass

UI_SCALE = max(1.0, ROOT_W / 1600.0)
KW = int(min(ROOT_W - 24 * UI_SCALE, 1240 * UI_SCALE))
KH = int(410 * UI_SCALE)
KX = (ROOT_W - KW) // 2
KY = ROOT_H - KH - int(76 * UI_SCALE)


def setup_uinput():
    fd = os.open('/dev/uinput', os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN)
    for k in range(1, 249):
        try:
            fcntl.ioctl(fd, UI_SET_KEYBIT, k)
        except OSError:
            pass
    buf = struct.pack('HHHH80sI', 0x03, 0x1d6b, 0x0104, 1, b'MUYU-TouchKBD2', 0)
    fcntl.ioctl(fd, UI_DEV_SETUP, buf)
    fcntl.ioctl(fd, UI_DEV_CREATE)
    time.sleep(0.4)
    return fd


UINPUT_FILE = setup_uinput()


def emit(code, val):
    os.write(UINPUT_FILE, struct.pack('qqHHI', 0, 0, EV_KEY, code, val))
    os.write(UINPUT_FILE, struct.pack('qqHHI', 0, 0, EV_SYN, SYN_REPORT, 0))


def tap_keycode(code, with_shift=False):
    if with_shift:
        emit(42, 1)
    emit(code, 1)
    emit(code, 0)
    if with_shift:
        emit(42, 0)


def tap_char(ch, force_shift=False):
    base = CHARMAP.get(ch)
    if not base:
        return
    code, needs_shift = base
    tap_keycode(code, needs_shift ^ force_shift)


def tap_ctrl_space():
    emit(29, 1)
    emit(57, 1)
    emit(57, 0)
    emit(29, 0)


def query_im_mode():
    try:
        out = subprocess.run(
            ["dbus-send", "--session", "--print-reply", "--dest=org.fcitx.Fcitx5",
             "/controller", "org.fcitx.Fcitx.Controller1.CurrentInputMethod"],
            capture_output=True, text=True, timeout=1.2).stdout
        if '"pinyin' in out:
            return 'zh'
        if '"keyboard-' in out:
            return 'en'
    except Exception:
        pass
    return None


def x11_root_geom(d, xid):
    w = d.create_resource_object('window', xid)
    g0 = w.get_geometry()
    rx = ry = 0
    cur = w
    for _ in range(8):
        g = cur.get_geometry()
        rx += g.x
        ry += g.y
        tree = cur.query_tree()
        parent = tree.parent
        if not parent or parent.id == tree.root.id or parent.id == cur.id:
            break
        cur = parent if hasattr(parent, 'get_geometry') else d.create_resource_object('window', parent)
    return rx, ry, g0.width, g0.height


class KbdWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='TouchKBD')
        self.set_decorated(False)
        self.set_default_size(KW, KH)
        self.set_resizable(False)
        self._above_sent = False
        self.shift = False
        self.ctrl_down = False
        self.alt_down = False
        self.im_mode = None
        self.page = 'letters'
        self._im_querying = False
        self._xd = None
        self._apply_attempt = 0
        self._last_fire = ('', 0.0)
        self._repeat_src = 0
        self.label_buttons = []
        self.status_label = None

        margin = int(10 * UI_SCALE)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=int(6 * UI_SCALE))
        outer.set_margin_top(margin)
        outer.set_margin_bottom(margin)
        outer.set_margin_start(margin)
        outer.set_margin_end(margin)
        self.set_child(outer)

        # Top info strip: mode + quick Chinese punctuation
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=int(6 * UI_SCALE))
        outer.append(top)
        self.status_label = Gtk.Label(label='中文拼音')
        self.status_label.set_hexpand(False)
        self.status_label.set_size_request(int(150 * UI_SCALE), int(48 * UI_SCALE))
        self.status_label.add_css_class('kbd-status')
        top.append(self.status_label)
        for i, (label, _, _) in enumerate(PUNCT):
            key = 'P%d' % i
            btn = Gtk.Button(label=label)
            btn.set_hexpand(True)
            btn.set_size_request(int(KW * 0.075), int(48 * UI_SCALE))
            btn.add_css_class('kbd-punct')
            btn.connect('clicked', self._on_btn_clicked, key)
            top.append(btn)
            self.label_buttons.append((btn, key))

        self.rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=int(8 * UI_SCALE))
        self.rows_box.set_vexpand(True)
        outer.append(self.rows_box)
        self.build_rows()

        fs = int(31 * UI_SCALE)
        pfs = int(25 * UI_SCALE)
        provider = Gtk.CssProvider()
        provider.load_from_data(f'''
            window, headerbar {{ background-color: #181825; color: #cdd6f4; background-image: none; }}
            window button, window button.text-button {{
                background-color: #313244; background-image: none;
                box-shadow: none; border: 1px solid #45475a;
                color: #cdd6f4;
                font-size: {fs}px; font-weight: bold;
                border-radius: {int(11*UI_SCALE)}px; padding: 2px;
            }}
            window button:active {{
                background-color: #585b70; background-image: none;
            }}
            window button.kbd-accent {{
                background-color: #45475a; background-image: none;
                border: 1px solid #6c7086;
            }}
            window button.kbd-punct {{
                font-size: {pfs}px;
                border-radius: {int(8*UI_SCALE)}px;
            }}
            window label.kbd-status {{
                font-size: {pfs}px; font-weight: bold; color: #a6e3a1;
                background-color: #313244; border-radius: {int(8*UI_SCALE)}px;
                min-width: {int(140*UI_SCALE)}px;
            }}
            window button label, window label.kbd-status {{ color: #cdd6f4; }}
            window button.kbd-status-on {{ background-color: #45475a; }}
        '''.encode())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        GLib.timeout_add(400, self.apply_x11_props, 0)
        GLib.timeout_add(2000, self.dump_button_coords)
        GLib.timeout_add(1500, self.schedule_im_poll)
        GLib.timeout_add(1000, self.keep_above_timer)
        self.schedule_im_poll()
        threading.Thread(target=self._evdev_loop, daemon=True).start()

    def clear_rows(self):
        for child in list(self.rows_box):
            self.rows_box.remove(child)
        self.label_buttons = [(b, k) for b, k in self.label_buttons if k.startswith('P')]

    def build_rows(self):
        self.clear_rows()
        rows = LETTER_ROWS if self.page == 'letters' else SYMBOL_ROWS
        margin = int(10 * UI_SCALE)
        row_h = int((KH - 2 * margin - int(48 * UI_SCALE) - int(6 * UI_SCALE) - 3 * int(8 * UI_SCALE)) / 4)
        for row in rows:
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=int(7 * UI_SCALE))
            self.rows_box.append(hbox)
            total = sum(w for _, w in row)
            avail = KW - 2 * margin - (len(row) - 1) * int(7 * UI_SCALE) - 4
            for key, weight in row:
                btn = Gtk.Button()
                btn.set_size_request(max(24, int(avail * weight / total)), row_h)
                btn.set_hexpand(True)
                btn.set_vexpand(True)
                if key in ('BKSP', 'ENTER', 'IMTOGGLE', '123', 'ABC', 'SHIFT'):
                    btn.add_css_class('kbd-accent')
                self.set_btn_label(btn, key)
                btn.connect('clicked', self._on_btn_clicked, key)
                hbox.append(btn)
                self.label_buttons.append((btn, key))
        GLib.timeout_add(250, self.dump_button_coords)

    def switch_page(self, page):
        if self.page == page:
            return
        self.page = page
        self.build_rows()
        self.dump_button_coords()

    def _get_xd(self):
        if self._xd is None:
            self._xd = display.Display(os.environ["DISPLAY"])
        return self._xd

    def _on_btn_clicked(self, btn, key):
        self.fire_key(key)

    def fire_key(self, key):
        now = time.monotonic()
        lk, lt = self._last_fire
        if lk == key and (now - lt) < 0.22:
            return
        self._last_fire = (key, now)
        self.on_key(None, key)

    def keep_above_timer(self):
        try:
            if self.get_surface() is not None:
                d = self._get_xd()
                target = d.create_resource_object('window', self.get_surface().get_xid())
                target.configure(stack_mode=X.Above)
                # flush() only queues the request; never round-trip in a GLib timer
                # (sync() could block the whole main loop, freezing the socket server).
                d.flush()
        except Exception:
            self._xd = None
        return True

    def _button_at_point(self, x, y):
        try:
            surf = self.get_surface()
            d = self._get_xd()
            px, py, gw, gh = x11_root_geom(d, surf.get_xid())
            sw = max(1, surf.get_width())
            sh = max(1, surf.get_height())
            sx, sy = gw / float(sw), gh / float(sh)
            for btn, key in self.label_buttons:
                ok, rect = btn.compute_bounds(self)
                if not ok:
                    continue
                try:
                    rx, ry, rw, rh = rect.get_x(), rect.get_y(), rect.get_width(), rect.get_height()
                except Exception:
                    rx, ry, rw, rh = rect.origin.x, rect.origin.y, rect.size.width, rect.size.height
                bx0 = px + rx * sx - 4
                by0 = py + ry * sy - 4
                bx1 = px + (rx + rw) * sx + 4
                by1 = py + (ry + rh) * sy + 4
                if bx0 <= x <= bx1 and by0 <= y <= by1:
                    return (btn, key)
        except Exception as e:
            print('button_at_point err:', e, flush=True)
        return None

    def stop_repeat(self):
        if self._repeat_src:
            GLib.source_remove(self._repeat_src)
            self._repeat_src = 0

    def start_repeat(self):
        self.stop_repeat()
        def tick():
            emit(14, 1)
            emit(14, 0)
            return True
        self._repeat_src = GLib.timeout_add(95, tick)

    def _on_evdev_tap(self, x, y):
        try:
            if not self.get_visible():
                return False
            if not (KX - 8 <= x <= KX + KW + 8 and KY - 8 <= y <= KY + KH + 8):
                return False
            hit = self._button_at_point(x, y)
            if hit is not None:
                self.fire_key(hit[1])
        except Exception as e:
            print('evdev tap err:', e, flush=True)
        return False

    @staticmethod
    def _find_touch_devs():
        devs = {}
        try:
            blocks = open('/proc/bus/input/devices').read().split('\n\n')
        except Exception:
            return devs
        for block in blocks:
            mname = re.search(r'N: Name="([^"]+)"', block)
            mev = re.search(r'^H: Handlers=(.*)$', block, re.M)
            mabs = re.search(r'^B: ABS=([0-9a-fA-F]+)', block, re.M)
            if not (mname and mev and mabs):
                continue
            name = mname.group(1)
            if 'Touchpad' in name or 'TouchKBD' in name or 'MUYU-' in name:
                continue
            if not (int(mabs.group(1), 16) & (1 << 53)):
                continue
            m = re.search(r'\bevent\d+\b', mev.group(1))
            if not m:
                continue
            devs['/dev/input/' + m.group(0)] = name
        return devs

    def _evdev_loop(self):
        UIABS = lambda code: (2 << 30) | (ord('E') << 8) | (0x40 + code) | (24 << 16)
        fds = {}
        info = {}
        st = {}
        rbuf = {}
        last_scan = 0.0
        while True:
            try:
                now = time.monotonic()
                if now - last_scan > 5.0 or not fds:
                    last_scan = now
                    found = self._find_touch_devs()
                    for p in list(fds.keys()):
                        if p not in found:
                            try:
                                os.close(fds[p])
                            except Exception:
                                pass
                            info.pop(fds[p], None)
                            st.pop(fds[p], None)
                            rbuf.pop(fds[p], None)
                            del fds[p]
                    for p in found:
                        if p in fds:
                            continue
                        try:
                            fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
                            ranges = []
                            for code in (53, 54):
                                b = bytearray(24)
                                fcntl.ioctl(fd, UIABS(code), b, True)
                                vals = struct.unpack('iiiiii', bytes(b))
                                ranges.extend((vals[1], vals[2]))
                            minx, maxx, miny, maxy = ranges
                            if maxx <= minx or maxy <= miny:
                                os.close(fd)
                                continue
                            fds[p] = fd
                            info[fd] = (p, minx, maxx, miny, maxy)
                            st[fd] = {'slot': 0, 'slots': {}, 'down': None}
                            rbuf[fd] = b''
                            print('evdev touch watching', p, found[p], (minx, maxx, miny, maxy), flush=True)
                        except Exception as e:
                            print('evdev open err', p, e, flush=True)
                has_down = any(s.get('down') is not None for s in st.values())
                ready, _, _ = select.select(list(fds.values()), [], [], 0.1 if has_down else 1.0)
                for fd in ready:
                    try:
                        chunk = os.read(fd, 24 * 64)
                    except (BlockingIOError, OSError):
                        continue
                    if not chunk:
                        continue
                    data = rbuf.get(fd, b'') + chunk
                    n = len(data) // 24 * 24
                    rbuf[fd] = data[n:]
                    s = st[fd]
                    _, minx, maxx, miny, maxy = info[fd]
                    for off in range(0, n, 24):
                        _sec, _usec, typ, code, val = struct.unpack_from('qqHHI', data, off)
                        if typ == 3:
                            if code == 47:
                                s['slot'] = val
                            elif code == 57:
                                sl = s['slots'].setdefault(s['slot'], {'id': None, 'x': None, 'y': None})
                                sl['id'] = None if (val & 0xffffffff) == 0xffffffff else val
                                if sl['id'] is None:
                                    sl['x'] = None
                                    sl['y'] = None
                            elif code == 53:
                                sl = s['slots'].setdefault(s['slot'], {'id': None, 'x': None, 'y': None})
                                sl['x'] = val
                            elif code == 54:
                                sl = s['slots'].setdefault(s['slot'], {'id': None, 'y': None})
                                sl['y'] = val
                        elif typ == 0 and code == 0:
                            active = [(d['x'], d['y']) for d in s['slots'].values()
                                      if d.get('id') is not None and d['x'] is not None and d['y'] is not None]
                            if not active:
                                dn = s['down']
                                if dn is not None:
                                    self.stop_repeat()
                                    s['down'] = None
                                    dt = time.monotonic() - dn[2]
                                    if dt < 0.6 and not dn[5] and not dn[6]:
                                        GLib.idle_add(self._on_evdev_tap, dn[3], dn[4])
                            else:
                                fx, fy = active[0]
                                px = (fx - minx) * ROOT_W / float(maxx - minx)
                                py = (fy - miny) * ROOT_H / float(maxy - miny)
                                if s['down'] is None:
                                    s['down'] = [px, py, time.monotonic(), px, py, False, False]
                                else:
                                    dn = s['down']
                                    dn[3] = px
                                    dn[4] = py
                                    if abs(px - dn[0]) > 70 or abs(py - dn[1]) > 70:
                                        dn[5] = True
                                        self.stop_repeat()
                                    elif not dn[5] and not dn[6] and time.monotonic() - dn[2] > 0.45:
                                        hit = self._button_at_point(dn[0], dn[1])
                                        if hit and hit[1] == 'BKSP':
                                            dn[6] = True
                                            GLib.idle_add(self.start_repeat)
                # Long-press detection while finger is stationary (no new evdev events).
                for s in st.values():
                    dn = s.get('down')
                    if dn is not None and not dn[5] and not dn[6] and time.monotonic() - dn[2] > 0.45:
                        hit = self._button_at_point(dn[0], dn[1])
                        if hit and hit[1] == 'BKSP':
                            dn[6] = True
                            GLib.idle_add(self.start_repeat)
            except Exception as e:
                print('evdev loop err:', e, flush=True)
                time.sleep(1.0)

    def dump_button_coords(self):
        import json
        try:
            if not self.get_visible():
                return False
            surf = self.get_surface()
            if surf is None:
                return False
            d = self._get_xd()
            px, py, gw, gh = x11_root_geom(d, surf.get_xid())
            sw = max(1, surf.get_width())
            sh = max(1, surf.get_height())
            sx, sy = gw / float(sw), gh / float(sh)
            coords = {}
            for btn, key in self.label_buttons:
                ok, rect = btn.compute_bounds(self)
                if ok:
                    try:
                        rx, ry, rw, rh = rect.get_x(), rect.get_y(), rect.get_width(), rect.get_height()
                    except Exception:
                        rx, ry, rw, rh = rect.origin.x, rect.origin.y, rect.size.width, rect.size.height
                    coords[key] = [int(px + (rx + rw / 2.0) * sx), int(py + (ry + rh / 2.0) * sy)]
            open('/tmp/touch-kbd-buttons.json', 'w').write(json.dumps(coords))
        except Exception as e:
            import traceback
            print('dump coords err:', traceback.format_exc(), flush=True)
        return False

    def set_btn_label(self, btn, key):
        if key == 'SHIFT':
            btn.set_label('⇧ 大写' if self.shift else '⇧ Shift')
            if self.shift:
                btn.add_css_class('kbd-status-on')
            else:
                btn.remove_css_class('kbd-status-on')
        elif key == 'IMTOGGLE':
            btn.set_label('中 / 英 · 中文' if self.im_mode == 'zh' else
                          '中 / 英 · 英文' if self.im_mode == 'en' else '中 / 英')
        elif key == '123':
            btn.set_label('123 符号')
        elif key == 'ABC':
            btn.set_label('ABC 字母')
        elif key in PUNCT_LABEL:
            btn.set_label(PUNCT_LABEL[key])
        elif key in SPECIAL:
            btn.set_label(SPECIAL[key][1])
        elif len(key) == 1:
            btn.set_label(key.upper() if (self.shift and key.isalpha()) else key)

    def refresh_labels(self):
        if self.status_label:
            self.status_label.set_label('中文拼音' if self.im_mode == 'zh' else
                                        '英文输入' if self.im_mode == 'en' else '中文 / 英文')
        for btn, key in self.label_buttons:
            self.set_btn_label(btn, key)

    def schedule_im_poll(self):
        if not self._im_querying:
            self._im_querying = True
            def worker():
                mode = query_im_mode()
                def apply():
                    self.im_mode = mode
                    self._im_querying = False
                    self.refresh_labels()
                    return False
                GLib.idle_add(apply)
            threading.Thread(target=worker, daemon=True).start()
        return True

    def apply_x11_props(self, attempt):
        try:
            self._apply_attempt += 1
            d = self._get_xd()
            surf = self.get_surface()
            if surf is not None and hasattr(surf, 'get_xid'):
                target = d.create_resource_object('window', surf.get_xid())
                wh_type = d.get_atom("WM_HINTS")
                try:
                    target.change_attributes(override_redirect=True)
                except Exception as oe:
                    print('override_redirect err:', oe, flush=True)
                target.change_property(wh_type, wh_type, 32, [1, 0, 1, 0, 0, 0, 0, 0, 0])
                take_focus = d.get_atom("WM_TAKE_FOCUS")
                try:
                    protos = [p for p in (target.get_wm_protocols() or []) if p != take_focus]
                    target.set_wm_protocols(protos)
                except Exception:
                    pass
                from Xlib.protocol import event as xevent
                net_state = d.get_atom("_NET_WM_STATE")
                above = d.get_atom("_NET_WM_STATE_ABOVE")
                skip_tb = d.get_atom("_NET_WM_STATE_SKIP_TASKBAR")
                ev = xevent.ClientMessage(
                    window=target, client_type=net_state,
                    data=(32, [1, above, skip_tb, 2, 0]))
                d.screen().root.send_event(
                    ev, event_mask=X.SubstructureNotifyMask | X.SubstructureRedirectMask)
                target.configure(x=KX, y=KY, width=KW, height=KH, stack_mode=X.Above)
                d.flush()
                print(f"X11 props applied: pos=({KX},{KY}) size=({KW},{KH})", flush=True)
                GLib.timeout_add(1500, self.dump_button_coords)
                return False
        except Exception as e:
            print("apply_x11_props err:", e, flush=True)
        if self._apply_attempt < 25:
            return True
        return False

    def on_key(self, btn, key):
        if key == 'IMTOGGLE':
            tap_ctrl_space()
            GLib.timeout_add(450, self._one_shot_poll)
            return
        if key == '123':
            self.switch_page('symbols')
            return
        if key == 'ABC':
            self.switch_page('letters')
            return
        if key == 'SHIFT':
            self.shift = not self.shift
            self.refresh_labels()
            return
        if key in ('CTRL', 'ALT'):
            val = not (self.ctrl_down if key == 'CTRL' else self.alt_down)
            if key == 'CTRL':
                self.ctrl_down = val
                emit(29, 1 if val else 0)
            else:
                self.alt_down = val
                emit(56, 1 if val else 0)
            if btn:
                btn.set_label(key + ('*' if val else ''))
            return
        if key in PUNCT_MAP:
            ch, sh = PUNCT_MAP[key]
            tap_char(ch, force_shift=sh)
            return
        if key in SPECIAL:
            tap_keycode(SPECIAL[key][0], self.shift and key == 'DEL')
            return
        ch = key
        if self.shift:
            shift_map = {'=': '+', '-': '_', '[': '{', ']': '}', ';': ':', "'": '"',
                         '\\': '|', ',': '<', '.': '>', '/': '?'}
            ch = shift_map.get(ch, ch.upper() if ch.isalpha() else ch)
        tap_char(ch)
        if self.shift:
            self.shift = False
            self.refresh_labels()

    def _one_shot_poll(self):
        self.schedule_im_poll()
        return False


class KbdApp(Gtk.Application):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.win = None
        self.sock_path = '/run/user/1000/touch-kbd.sock'

    def do_activate(self):
        if self.win is None:
            self.win = KbdWindow(self)
            self.win.set_visible(True)
            self.start_sock_server()
        self.win.show_kbd()

    def start_sock_server(self):
        try:
            if os.path.exists(self.sock_path):
                os.unlink(self.sock_path)
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(self.sock_path)
            os.chmod(self.sock_path, 0o666)
            srv.listen(8)
            srv.setblocking(False)
            self._srv = srv
            GLib.io_add_watch(srv.fileno(), GLib.IO_IN, self.on_sock_readable, srv)
        except Exception as e:
            print('sock server err:', e, flush=True)

    def on_sock_readable(self, fd, cond, srv):
        w = self.win
        try:
            conn, _ = srv.accept()
            conn.settimeout(0.5)
            cmd = conn.recv(64).decode(errors='ignore').strip()
            if cmd in ('show', 'auto-show', 'user-show'):
                if cmd == 'user-show':
                    try:
                        open(MANUAL_SHOW_FLAG, 'w').write(str(time.time()))
                    except Exception:
                        pass
                    if os.path.exists(USER_HIDE_FLAG):
                        try:
                            os.remove(USER_HIDE_FLAG)
                        except Exception:
                            pass
                w.show_kbd()
                resp = 'visible'
            elif cmd in ('hide', 'auto-hide', 'user-hide'):
                if cmd == 'auto-hide' and os.path.exists(MANUAL_SHOW_FLAG):
                    resp = 'visible'
                else:
                    if cmd != 'auto-hide':
                        try:
                            if os.path.exists(MANUAL_SHOW_FLAG):
                                os.remove(MANUAL_SHOW_FLAG)
                        except Exception:
                            pass
                        try:
                            open(USER_HIDE_FLAG, 'w').write(str(time.time()))
                        except Exception:
                            pass
                    w.stop_repeat()
                    w.set_visible(False)
                    resp = 'hidden'
            elif cmd == 'status':
                resp = 'visible' if w.get_visible() else 'hidden'
            elif cmd == 'user-toggle':
                if w.get_visible():
                    try:
                        if os.path.exists(MANUAL_SHOW_FLAG):
                            os.remove(MANUAL_SHOW_FLAG)
                    except Exception:
                        pass
                    try:
                        open(USER_HIDE_FLAG, 'w').write(str(time.time()))
                    except Exception:
                        pass
                    w.stop_repeat()
                    w.set_visible(False)
                    resp = 'hidden'
                else:
                    try:
                        open(MANUAL_SHOW_FLAG, 'w').write(str(time.time()))
                    except Exception:
                        pass
                    if os.path.exists(USER_HIDE_FLAG):
                        try:
                            os.remove(USER_HIDE_FLAG)
                        except Exception:
                            pass
                    w.show_kbd()
                    resp = 'visible'
            else:
                resp = 'unknown'
            try:
                conn.sendall((resp + '\n').encode())
            except Exception:
                pass
            conn.close()
        except Exception as e:
            print('sock conn err:', e, flush=True)
        return True


def _show_kbd(self):
    try:
        self._apply_attempt = 0
        surf = self.get_surface()
        if surf is not None and hasattr(surf, 'get_xid'):
            try:
                d = display.Display(os.environ['DISPLAY'])
                target = d.create_resource_object('window', surf.get_xid())
                target.change_attributes(override_redirect=True)
                d.flush()
            except Exception:
                pass
        self.set_visible(True)
        self.apply_x11_props(1)
        self.keep_above_timer()
        self.dump_button_coords()
    except Exception as e:
        print('show_kbd err:', e, flush=True)


KbdWindow.show_kbd = _show_kbd

app = KbdApp(application_id='com.muyu.touchkbd')
app.run()

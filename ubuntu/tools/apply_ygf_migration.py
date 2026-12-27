#!/usr/bin/env python3
"""Switch KDE Plasma desktop session from root to unprivileged user ygf."""
import os
import shutil

BAK = '/root/backup-pre-ygf'
os.makedirs(BAK, exist_ok=True)


def patch(path, pairs):
    s = open(path).read()
    orig = s
    for old, new in pairs:
        assert old in s, (path, 'missing:', old[:100])
        s = s.replace(old, new)
    if s == orig:
        return
    shutil.copy2(path, os.path.join(BAK, os.path.basename(path)))
    open(path, 'w').write(s)
    os.chmod(path, 0o755)
    print('patched', path)


patch('/usr/local/bin/start-desktop', [
    ('exec /usr/local/sbin/switch-desktop "$DESKTOP"',
     'exec /usr/sbin/runuser -u ygf -- /usr/local/sbin/switch-desktop "$DESKTOP"'),
])

patch('/usr/local/sbin/switch-desktop', [
    ('for f in glob.glob("/run/user/0/wayland-*"):',
     'for f in glob.glob("/run/user/1000/wayland-*") + glob.glob("/run/user/0/wayland-*"):'),
    ('"HOME": "/root",', '"HOME": "/home/ygf",\n        "USER": "ygf",\n        "LOGNAME": "ygf",'),
    ('"XDG_RUNTIME_DIR": "/run/user/0",', '"XDG_RUNTIME_DIR": "/run/user/1000",'),
    ('"XDG_CONFIG_HOME": "/root/.config",', '"XDG_CONFIG_HOME": "/home/ygf/.config",'),
    ('"XDG_DATA_HOME": "/root/.local/share",', '"XDG_DATA_HOME": "/home/ygf/.local/share",'),
    ('"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/0/bus",',
     '"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",'),
    ('os.makedirs("/run/user/0", mode=0o700, exist_ok=True)\n    os.chmod("/run/user/0", 0o700)',
     'os.makedirs("/run/user/1000", mode=0o700, exist_ok=True)\n    os.chmod("/run/user/1000", 0o700)'),
    ('if not os.path.exists("/run/user/0/bus"):', 'if not os.path.exists("/run/user/1000/bus"):'),
    ('"--address=unix:path=/run/user/0/bus"', '"--address=unix:path=/run/user/1000/bus"'),
    ('"--config=/root/.config/weston.ini"', '"--config=/home/ygf/.config/weston.ini"'),
])

patch('/usr/local/sbin/start-plasma', [
    ('export HOME=/root\nexport USER=root\nexport LOGNAME=root',
     'export HOME=/home/ygf\nexport USER=ygf\nexport LOGNAME=ygf'),
    ('export XDG_RUNTIME_DIR=/run/user/0\nexport XDG_CONFIG_HOME=/root/.config\nexport XDG_DATA_HOME=/root/.local/share',
     'export XDG_RUNTIME_DIR=/run/user/1000\nexport XDG_CONFIG_HOME=/home/ygf/.config\nexport XDG_DATA_HOME=/home/ygf/.local/share'),
    ('mkdir -p /run/user/0 /run/dbus\nchmod 700 /run/user/0',
     'mkdir -p /run/user/1000 /run/dbus\nchmod 700 /run/user/1000'),
    ('export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/0/bus\nif [ ! -S /run/user/0/bus ]; then\n    dbus-daemon --session --fork --address="$DBUS_SESSION_BUS_ADDRESS" >/dev/null 2>&1 || true\nfi',
     'export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus\nif [ ! -S /run/user/1000/bus ]; then\n    dbus-daemon --session --fork --address="$DBUS_SESSION_BUS_ADDRESS" >/dev/null 2>&1 || true\nfi'),
    ('mkdir -p /root/.config /root/.local/share/kscreen',
     'mkdir -p /home/ygf/.config /home/ygf/.local/share/kscreen'),
    ('/root/.config/', '/home/ygf/.config/'),
    ('cd /root\n', 'cd /home/ygf\n'),
    ('rm -f /run/user/0/wayland-0 /run/user/0/wayland-0.lock /tmp/.X11-unix/X0',
     'rm -f /run/user/1000/wayland-0 /run/user/1000/wayland-0.lock /tmp/.X11-unix/X0'),
])

patch('/usr/local/sbin/muyu-plasma-postsetup', [
    ('"HOME": "/root",', '"HOME": "/home/ygf",'),
    ('"XDG_RUNTIME_DIR": "/run/user/0",', '"XDG_RUNTIME_DIR": "/run/user/1000",'),
    ('"XDG_CONFIG_HOME": "/root/.config",', '"XDG_CONFIG_HOME": "/home/ygf/.config",'),
    ('"XDG_DATA_HOME": "/root/.local/share",', '"XDG_DATA_HOME": "/home/ygf/.local/share",'),
    ('"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/0/bus",',
     '"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",'),
])

patch('/usr/local/bin/run-kbd', [
    ('export XDG_RUNTIME_DIR=/run/user/0', 'export XDG_RUNTIME_DIR=/run/user/1000'),
    ('unix:path=/run/user/0/bus', 'unix:path=/run/user/1000/bus'),
    ("sock_path = '/run/touch-kbd.sock'", "sock_path = '/run/user/1000/touch-kbd.sock'"),
])

patch('/usr/local/sbin/muyu-kbd-auto.py', [
    ("XDG_RUNTIME_DIR='/run/user/0',", "XDG_RUNTIME_DIR='/run/user/1000',"),
    ("DBUS_SESSION_BUS_ADDRESS='unix:path=/run/user/0/bus',",
     "DBUS_SESSION_BUS_ADDRESS='unix:path=/run/user/1000/bus',"),
    ("HOME='/root',", "HOME='/home/ygf',"),
    ("open('/run/muyu-kbd-auto.lock', 'w')", "open('/run/user/1000/muyu-kbd-auto.lock', 'w')"),
    ("SOCK_PATH = '/run/touch-kbd.sock'", "SOCK_PATH = '/run/user/1000/touch-kbd.sock'"),
])

patch('/usr/local/bin/touch-kbd.py', [
    ('os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/0")',
     'os.environ.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")'),
    ('os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/0/bus")',
     'os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")'),
    ("MANUAL_SHOW_FLAG = '/run/touch-kbd-manual-show'",
     "MANUAL_SHOW_FLAG = '/run/user/1000/touch-kbd-manual-show'"),
    ("USER_HIDE_FLAG = '/run/touch-kbd-user-hide'",
     "USER_HIDE_FLAG = '/run/user/1000/touch-kbd-user-hide'"),
    ("self.sock_path = '/run/touch-kbd.sock'", "self.sock_path = '/run/user/1000/touch-kbd.sock'"),
    ("_lock_fd = open('/run/touch-kbd.lock', 'w')", "_lock_fd = open('/run/user/1000/touch-kbd.lock', 'w')"),
])

patch('/usr/local/sbin/muyu-lock-on-boot.py', [
    ("os.environ['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=/run/user/0/bus'",
     "os.environ['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=/run/user/1000/bus'\n"
     "if os.path.exists('/etc/muyu/no-boot-lock'):\n"
     "    log('boot lock disabled by /etc/muyu/no-boot-lock')\n"
     "    raise SystemExit(0)"),
])

patch('/sbin/muyu-init', [
    ('mkdir -p /run /run/sshd /dev/pts /tmp /var/lib/misc',
     'mkdir -p /run /run/sshd /dev/pts /tmp /var/lib/misc /run/user/1000\n'
     'chown ygf:ygf /run/user/1000 2>/dev/null || true\n'
     'chmod 700 /run/user/1000 2>/dev/null || true\n'
     'chmod 666 /dev/uinput 2>/dev/null || true'),
])

# udev rule so ygf can always write /dev/uinput
open('/etc/udev/rules.d/99-muyu-uinput.rules', 'w').write('KERNEL=="uinput", MODE="0666"\n')

# Language environment for ygf shell
prof = '/home/ygf/.profile'
s = open(prof).read()
if 'zh_CN.UTF-8' not in s:
    s += '\nexport LANG=zh_CN.UTF-8\nexport LANGUAGE=zh_CN:zh\n'
    open(prof, 'w').write(s)
    shutil.chown(prof, user='ygf', group='ygf')

os.makedirs('/etc/muyu', exist_ok=True)
print('YGF MIGRATION PATCH COMPLETE')

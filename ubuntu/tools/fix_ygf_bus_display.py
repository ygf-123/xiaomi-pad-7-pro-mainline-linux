#!/usr/bin/env python3
"""Ensure single session bus and dynamic Xwayland DISPLAY for ygf desktop."""
import os
import shutil

BAK = '/root/backup-pre-ygf'
os.makedirs(BAK, exist_ok=True)


def patch(path, pairs):
    s = open(path).read()
    orig = s
    for old, new in pairs:
        assert old in s, (path, 'missing:', old[:120])
        s = s.replace(old, new, 1)
    if s == orig:
        return
    dst = os.path.join(BAK, os.path.basename(path) + '.busbak')
    if not os.path.exists(dst):
        shutil.copy2(path, dst)
    open(path, 'w').write(s)
    print('patched', path)


patch('/sbin/muyu-init', [
    ('rm -f /tmp/.X11-unix/X* /run/user/1000/wayland-0* /run/user/1000/bus 2>/dev/null || true',
     'rm -f /tmp/.X11-unix/X* /tmp/.X*-lock /run/user/1000/wayland-0* /run/user/1000/bus 2>/dev/null || true'),
])

patch('/usr/local/sbin/switch-desktop', [
    ('''        subprocess.run([
            "dbus-daemon", "--session", "--fork",
            "--address=unix:path=/run/user/1000/bus"
        ], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.5)''',
     '''        subprocess.Popen([
            "dbus-daemon", "--session", "--nofork",
            "--address=unix:path=/run/user/1000/bus"
        ], env=env, stdin=subprocess.DEVNULL,
           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
           start_new_session=True)
        time.sleep(0.8)'''),
])

patch('/usr/local/sbin/start-plasma', [
    ('''# Wait for both wayland socket and X11 socket X0 to come up.
for i in $(seq 1 60); do
    if [ -S /run/user/1000/wayland-0 ] && [ -S /tmp/.X11-unix/X0 ]; then
        break
    fi
    sleep 0.25
done
sleep 2

# Now that KWin owns wayland-0 and :0, export them for Plasma shell components.
export WAYLAND_DISPLAY=wayland-0
export DISPLAY=:0''',
     '''# Wait for wayland socket and any Xwayland X socket to come up.
for i in $(seq 1 60); do
    if [ -S /run/user/1000/wayland-0 ] && ls /tmp/.X11-unix/X* >/dev/null 2>&1; then
        break
    fi
    sleep 0.25
done
sleep 2

# Xwayland picks the first free display number (may be :0, :1, :2 ...).
XNUM=$(ls /tmp/.X11-unix/X* 2>/dev/null | sed 's/.*X//' | sort -n | tail -n1)
export WAYLAND_DISPLAY=wayland-0
export DISPLAY=":${XNUM:-0}"
echo "Xwayland display=$DISPLAY" >>/tmp/start-plasma.log'''),
])

patch('/usr/local/sbin/muyu-kbd-auto.py', [
    ("    DISPLAY=':0',",
     "    DISPLAY=':' + (max([int(p.rsplit('X',1)[1]) for p in __import__('glob').glob('/tmp/.X11-unix/X*') if p.rsplit('X',1)[1].isdigit()] + [0])),"),
])

patch('/usr/local/bin/run-kbd', [
    ('export DISPLAY=${DISPLAY:-:0}',
     'XNUM=$(ls /tmp/.X11-unix/X* 2>/dev/null | sed "s/.*X//" | sort -n | tail -n1)\nexport DISPLAY=":${XNUM:-0}"'),
])

print('SINGLE BUS + DYNAMIC DISPLAY FIX APPLIED')

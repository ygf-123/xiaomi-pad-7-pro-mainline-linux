#!/usr/bin/env python3
"""Final fixes for single session bus and clean X11 display for ygf desktop."""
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
    if not os.path.exists(os.path.join(BAK, os.path.basename(path) + '.finalbak')):
        shutil.copy2(path, os.path.join(BAK, os.path.basename(path) + '.finalbak'))
    open(path, 'w').write(s)
    print('patched', path)


patch('/sbin/muyu-init', [
    ('chmod 700 /run/user/1000 2>/dev/null || true',
     'chmod 700 /run/user/1000 2>/dev/null || true\n'
     'rm -f /tmp/.X11-unix/X* /run/user/1000/wayland-0* /run/user/1000/bus 2>/dev/null || true'),
])

patch('/usr/local/sbin/switch-desktop', [
    ('''    if not os.path.exists("/run/user/1000/bus"):
        subprocess.run([
            "dbus-daemon", "--session", "--fork",
            "--address=unix:path=/run/user/1000/bus"
        ], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)''',
     '''    try:
        subprocess.run(["gdbus", "call", "--address=unix:path=/run/user/1000/bus",
                        "--dest=org.freedesktop.DBus", "--object-path=/org/freedesktop/Dbus",
                        "--method=org.freedesktop.DBus.Peer.Ping"],
                       env=env, capture_output=True, timeout=3, check=True)
    except Exception:
        for f in glob.glob("/run/user/1000/bus*"):
            try:
                os.unlink(f)
            except Exception:
                pass
        subprocess.run([
            "dbus-daemon", "--session", "--fork",
            "--address=unix:path=/run/user/1000/bus"
        ], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.5)'''),
])

patch('/usr/local/sbin/start-plasma', [
    ('''export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
if [ ! -S /run/user/1000/bus ]; then
    dbus-daemon --session --fork --address="$DBUS_SESSION_BUS_ADDRESS" >/dev/null 2>&1 || true
fi''',
     '''export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
# Session bus is started once by switch-desktop; wait for it to answer.
for i in $(seq 1 20); do
    gdbus call --address="$DBUS_SESSION_BUS_ADDRESS" --dest=org.freedesktop.DBus \\
        --object-path=/org/freedesktop/Dbus --method=org.freedesktop.DBus.Peer.Ping >/dev/null 2>&1 && break
    sleep 0.25
done'''),
    ('rm -f /run/user/1000/wayland-0 /run/user/1000/wayland-0.lock /tmp/.X11-unix/X0',
     'rm -f /run/user/1000/wayland-0 /run/user/1000/wayland-0.lock /tmp/.X11-unix/X* 2>/dev/null || true'),
])

print('FINAL YGF FIXES APPLIED')

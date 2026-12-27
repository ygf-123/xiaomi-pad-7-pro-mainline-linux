#!/usr/bin/env python3
"""Keep touch-kbd.py resident (hidden); display is toggled only from the taskbar."""
import fcntl, glob, os, socket, subprocess, time

XNUM = max([int(p.rsplit('X', 1)[1]) for p in glob.glob('/tmp/.X11-unix/X*')
            if p.rsplit('X', 1)[1].isdigit()] + [0])

os.environ.update(
    XDG_RUNTIME_DIR='/run/user/1000',
    DBUS_SESSION_BUS_ADDRESS='unix:path=/run/user/1000/bus',
    WAYLAND_DISPLAY='wayland-0',
    DISPLAY=':' + str(XNUM),
    HOME='/home/ygf',
    PATH='/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin',
    GDK_BACKEND='x11',
)

_lfd = open('/run/user/1000/muyu-kbd-auto.lock', 'w')
try:
    fcntl.flock(_lfd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    raise SystemExit(0)

SOCK_PATH = '/run/user/1000/touch-kbd.sock'
LOG = open('/tmp/muyu-kbd-auto.log', 'w', buffering=1)
def log(m):
    LOG.write(time.strftime('%H:%M:%S ') + m + '\n')

def sock_cmd(cmd):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(1.0)
        s.connect(SOCK_PATH)
        s.sendall(cmd.encode())
        r = s.recv(64).decode(errors='ignore').strip()
        s.close()
        return r
    except Exception:
        return None

def ensure_started():
    if sock_cmd('status') is not None:
        return True
    env = dict(os.environ)
    lf = open('/tmp/touch-kbd.log', 'ab', buffering=0)
    subprocess.Popen(['python3', '/usr/local/bin/touch-kbd.py'], env=env,
                     stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT,
                     start_new_session=True)
    for _ in range(30):
        time.sleep(0.1)
        if sock_cmd('status') is not None:
            return True
    return False

log('kbd resident daemon started (taskbar-only toggle)')
while True:
    st = sock_cmd('status')
    if st is None:
        if ensure_started():
            sock_cmd('hide')
            log('touch-kbd started hidden; waiting for taskbar toggle')
        else:
            log('failed to start touch-kbd.py')
            time.sleep(3.0)
    time.sleep(2.0)

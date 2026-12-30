#!/usr/bin/env python3
"""Keep touch-kbd.py resident (hidden); display is toggled only from the taskbar.

Self-healing behaviour (2026-12-28):
- The pre-fix touch-kbd.py could wedge inside an Xlib round-trip right after the
  lid-close lock/blank, leaving the unix socket unanswered forever.  Then every
  ensure_started() spawn only hit the old flock and exited, spamming a new
  MUYU-TouchKBD2 uinput device every 8 s (700+ in ~1.5 h).
- Now: if a touch-kbd.py process exists but stops answering 'status' for
  > STALE_SEC, it is killed (TERM, then KILL) and a fresh instance is started.
- Startup wait is 12 s (GTK4 cold start takes ~4-6 s on this tablet), and the
  polling interval is 2 s.
"""
import fcntl, os, signal, socket, subprocess, time

os.environ.update(
    XDG_RUNTIME_DIR='/run/user/1000',
    DBUS_SESSION_BUS_ADDRESS='unix:path=/run/user/1000/bus',
    WAYLAND_DISPLAY='wayland-0',
    DISPLAY=':' + str(max([int(p.rsplit('X',1)[1]) for p in __import__('glob').glob('/tmp/.X11-unix/X*') if p.rsplit('X',1)[1].isdigit()] + [0])),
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

def kbd_pids():
    """PIDs of running touch-kbd.py processes (excluding this daemon)."""
    try:
        out = subprocess.run(['pgrep', '-f', '^python3 /usr/local/bin/touch-kbd.py$'],
                             capture_output=True, text=True, timeout=3).stdout
        return [int(x) for x in out.split() if x.isdigit()]
    except Exception:
        return []

def proc_age(pid):
    try:
        with open('/proc/%d/stat' % pid) as f:
            parts = f.read().rsplit(')', 1)[1].split()
        # after comm: state(0) ... starttime is field 22 => index 19 after comm
        start_ticks = int(parts[19])
        with open('/proc/uptime') as f:
            uptime = float(f.read().split()[0])
        return uptime - start_ticks / os.sysconf('SC_CLK_TCK')
    except Exception:
        return 9999.0

def kill_stale(pids):
    """Terminate unresponsive touch-kbd.py instances (TERM, then KILL)."""
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except Exception:
            pass
    deadline = time.time() + 2.0
    while time.time() < deadline:
        if not [p for p in pids if os.path.exists('/proc/%d' % p)]:
            break
        time.sleep(0.1)
    for pid in pids:
        if os.path.exists('/proc/%d' % pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass

def ensure_started():
    env = dict(os.environ)
    lf = open('/tmp/touch-kbd.log', 'ab', buffering=0)
    try:
        subprocess.Popen(['python3', '/usr/local/bin/touch-kbd.py'], env=env,
                         stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT,
                         start_new_session=True)
    except Exception as e:
        log('spawn failed: %r' % (e,))
        return False
    for _ in range(60):          # up to 12 s
        time.sleep(0.2)
        if sock_cmd('status') is not None:
            return True
    return False

MANUAL_SHOW_FLAG = '/run/user/1000/touch-kbd-manual-show'


def session_locked():
    """True/False if the KDE screensaver answers, else None."""
    try:
        env = dict(os.environ)
        env.setdefault('XDG_RUNTIME_DIR', '/run/user/1000')
        env.setdefault('DBUS_SESSION_BUS_ADDRESS', 'unix:path=/run/user/1000/bus')
        r = subprocess.run(['/usr/bin/qdbus', 'org.kde.screensaver', '/ScreenSaver', 'GetActive'],
                           capture_output=True, text=True, timeout=3, env=env)
        out = (r.stdout or '').strip()
        if out == 'true':
            return True
        if out == 'false':
            return False
    except Exception:
        pass
    return None


log('kbd resident daemon started (taskbar-only toggle)')
last_good = time.time()
auto_shown = False          # keyboard was auto-shown by us for the lock screen
while True:
    st = sock_cmd('status')
    if st is not None:
        last_good = time.time()
    else:
        pids = kbd_pids()
        if pids:
            # Process exists but does not answer: give a fresh one time to bind
            # the socket, then treat as wedged and replace it.
            age = min(proc_age(p) for p in pids)
            if time.time() - last_good > 8.0 and age > 20.0:
                log('touch-kbd unresponsive for %.0fs (pid %s) -> killing' %
                    (time.time() - last_good, ','.join(map(str, pids))))
                kill_stale(pids)
                last_good = time.time()
                pids = []
        if not pids:
            if ensure_started():
                locked = session_locked()
                if locked:
                    sock_cmd('show')
                    auto_shown = True
                    log('touch-kbd started visible (lock screen)')
                else:
                    sock_cmd('hide')
                    auto_shown = False
                    log('touch-kbd started hidden; waiting for taskbar toggle')
                last_good = time.time()
            else:
                log('failed to start touch-kbd.py')
                time.sleep(2.0)
    # Lock screen: the taskbar (and its keyboard toggle) is hidden, so show the
    # touch keyboard automatically so the password can be typed; hide it again
    # after unlock unless the user explicitly showed it (taskbar toggle).
    st = sock_cmd('status')
    locked = session_locked()
    if st is not None and locked is True:
        if st != 'visible':
            sock_cmd('show')
            auto_shown = True
            log('lock screen detected -> touch keyboard shown')
    elif st is not None and locked is False and auto_shown:
        auto_shown = False
        if not os.path.exists(MANUAL_SHOW_FLAG):
            sock_cmd('hide')
            log('session unlocked -> touch keyboard hidden')
    time.sleep(2.0)
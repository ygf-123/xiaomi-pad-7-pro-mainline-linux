#!/usr/bin/env python3
"""Lock the KDE Plasma session once at boot, after the screen locker is ready.

Runs as ygf inside the migrated desktop session (uid 1000, /run/user/1000).
Set /etc/muyu/no-boot-lock to disable (debug only).
"""
import os
import subprocess
import time

os.environ['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=/run/user/1000/bus'
LOG = '/tmp/muyu-lock-on-boot.log'
DISABLE_FLAG = '/etc/muyu/no-boot-lock'


def log(msg):
    try:
        with open(LOG, 'a') as f:
            f.write('%s %s\n' % (time.strftime('%H:%M:%S'), msg))
    except Exception:
        pass


def q(method):
    return subprocess.run(
        ['/usr/bin/qdbus', 'org.kde.screensaver', '/ScreenSaver', method],
        capture_output=True, text=True, timeout=5)


def main():
    if os.path.exists(DISABLE_FLAG):
        log('boot lock disabled by %s' % DISABLE_FLAG)
        return 0
    log('boot lock watcher started')
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            st = q('GetActive')
            if st.returncode == 0:
                val = st.stdout.strip()
                if val == 'true':
                    log('already locked')
                    return 0
                if val == 'false':
                    r = q('Lock')
                    log('Lock() rc=%s out=%s err=%s' % (r.returncode, r.stdout.strip(), r.stderr.strip()))
                    if r.returncode == 0:
                        time.sleep(1.5)
                        chk = q('GetActive')
                        log('post-lock GetActive=%s' % chk.stdout.strip())
                        if chk.stdout.strip() == 'true':
                            log('boot lock OK')
                            return 0
        except Exception as e:
            log('retry: %s' % e)
        time.sleep(1)
    log('timeout waiting for screen locker')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())

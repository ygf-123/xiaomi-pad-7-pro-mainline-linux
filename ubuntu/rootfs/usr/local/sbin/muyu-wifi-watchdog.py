#!/usr/bin/env python3
"""muyu Wi-Fi supervisor (non-systemd, 2026-12-28).

Why this exists
---------------
The NetworkManager + D-Bus wpa_supplicant (-u -s) path started by the old
muyu-net marks wlan0 as "unmanaged" on this kernel (NM 1.46 reports state
unmanaged/reason none and never spawns its supplicant), so after every reboot
wlan0 had no association and no IP.  The earlier fallback did work: plain
wpa_supplicant -i <iface> -c /etc/wpa_supplicant.conf -D nl80211 followed by
busybox udhcpc (<局域网IP> lease was obtained that way on 12-27).

What it does (loop every 5 s, pure stdlib)
------------------------------------------
1. Ensures /run/wpa_supplicant/wlan0 exists and the interface is UP.
2. Ensures exactly one wpa_supplicant owns the interface; restarts it if dead.
3. On wpa_state=COMPLETED: ensures a DHCP lease (busybox udhcpc) and that the
   default route exists; on loss of association for >15 s it flushes the stale
   address and stops udhcpc so a new lease can be acquired after reconnect.
4. If wpa_supplicant sits in DISCONNECTED/INACTIVE for a while it nudges it
   with `wpa_cli reassociate` (at most every 20 s).  SCANNING is left alone:
   wpa_supplicant keeps scanning for the configured SSID by itself.
5. Logs state changes (not every poll) to /tmp/muyu-wifi.log.
"""
import fcntl
import os
import subprocess
import sys
import time

IFACE = None
WPA_CONF = '/etc/wpa_supplicant.conf'
WPA = '/usr/sbin/wpa_supplicant'
WPA_CLI = '/usr/sbin/wpa_cli'
UDHCPC = '/usr/local/bin/busybox'
UDHCPC_SCRIPT = '/etc/udhcpc/default.script'
LOG_PATHS = ['/tmp/muyu-wifi.log', '/tmp/wpa_supplicant.log', '/tmp/udhcpc.log']


def log(msg):
    line = time.strftime('%Y-%m-%d %H:%M:%S ') + msg
    try:
        sys.stdout.write(line + '\n')
        sys.stdout.flush()
    except Exception:
        pass


def run(cmd, timeout=6):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or '').strip(), (r.stderr or '').strip()
    except Exception as e:
        return 255, '', repr(e)


def find_iface():
    rc, out, _ = run(['/usr/sbin/iw', 'dev'])
    if rc == 0:
        for line in out.splitlines():
            s = line.strip()
            if s.startswith('Interface '):
                return s.split()[1]
    for name in ('wlan0', 'wlp1s0'):
        if os.path.isdir('/sys/class/net/' + name):
            return name
    return None


def pids_matching(pat):
    rc, out, _ = run(['pgrep', '-f', pat])
    if rc != 0:
        return []
    return [int(x) for x in out.split() if x.isdigit()]


def wpa_status(iface):
    rc, out, _ = run([WPA_CLI, '-i', iface, 'status'], timeout=5)
    if rc != 0:
        return None
    d = {}
    for line in out.splitlines():
        if '=' in line:
            k, v = line.split('=', 1)
            d[k.strip()] = v.strip()
    return d


def start_supplicant(iface):
    # Kill any foreign supplicant (e.g. D-Bus -u instance) so only ours owns the iface.
    for pid in pids_matching('^/usr/sbin/wpa_supplicant'):
        try:
            os.kill(pid, 15)
        except Exception:
            pass
    time.sleep(0.5)
    for pid in pids_matching('^/usr/sbin/wpa_supplicant'):
        try:
            os.kill(pid, 9)
        except Exception:
            pass
    os.makedirs('/run/wpa_supplicant', exist_ok=True)
    run(['ip', 'link', 'set', iface, 'up'])
    log('starting wpa_supplicant on %s' % iface)
    try:
        with open('/tmp/wpa_supplicant.log', 'ab') as lf:
            subprocess.Popen([WPA, '-i', iface, '-c', WPA_CONF, '-D', 'nl80211',
                              '-f', '/tmp/wpa_supplicant.log'],
                             stdin=subprocess.DEVNULL, stdout=lf, stderr=lf,
                             start_new_session=True)
    except Exception as e:
        log('failed to launch wpa_supplicant: %r' % (e,))
        return False
    time.sleep(1.0)
    ok = bool(pids_matching(r'^/usr/sbin/wpa_supplicant .*-i %s ' % iface))
    if not ok:
        log('wpa_supplicant did not stay alive')
    return ok


def supplicant_alive(iface):
    return bool(pids_matching(r'^/usr/sbin/wpa_supplicant .*-i %s ' % iface))


def have_ipv4(iface):
    rc, out, _ = run(['ip', '-4', '-o', 'addr', 'show', 'dev', iface])
    return rc == 0 and 'inet ' in out


def have_default_route(iface):
    rc, out, _ = run(['ip', 'route', 'show', 'default', 'dev', iface])
    return rc == 0 and out.strip() != ''


def udhcpc_running(iface):
    return bool(pids_matching(r'udhcpc .*-i %s( |$)' % iface))


def start_udhcpc(iface):
    log('starting udhcpc on %s' % iface)
    try:
        with open('/tmp/udhcpc.log', 'ab') as lf:
            subprocess.Popen([UDHCPC, 'udhcpc', '-i', iface, '-b', '-t', '0', '-T', '3',
                              '-s', UDHCPC_SCRIPT, '-p', '/run/udhcpc.%s.pid' % iface],
                             stdin=subprocess.DEVNULL, stdout=lf, stderr=lf,
                             start_new_session=True)
    except Exception as e:
        log('failed to launch udhcpc: %r' % (e,))


def kill_udhcpc(iface):
    for pid in pids_matching(r'udhcpc .*-i %s( |$)' % iface):
        try:
            os.kill(pid, 15)
        except Exception:
            pass


def flush_addr(iface):
    run(['ip', 'addr', 'flush', 'dev', iface])
    run(['ip', 'route', 'del', 'default', 'dev', iface])


def main():
    lock = open('/run/muyu-wifi-watchdog.lock', 'w')
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0

    log('wifi watchdog started (pid %d)' % os.getpid())
    iface = None
    last_state = None
    not_completed_since = None
    last_reassoc = 0.0
    last_start_try = 0.0
    dhcp_wait_since = None
    dhcp_retry_at = 0.0
    while True:
        try:
            if iface is None or not os.path.isdir('/sys/class/net/' + iface):
                iface = find_iface()
                if iface is None:
                    if time.time() - last_start_try > 30:
                        last_start_try = time.time()
                        log('no Wi-Fi interface yet')
                    time.sleep(3)
                    continue
                log('using interface %s' % iface)
                last_state = None

            if not supplicant_alive(iface):
                # Do not spin: retry at most every 5 s.
                start_supplicant(iface)
                last_state = None
                time.sleep(2)
                continue

            st = wpa_status(iface)
            state = st.get('wpa_state') if st else None
            if state != last_state:
                extra = ''
                if st:
                    extra = ' ssid=%s bssid=%s freq=%s' % (
                        st.get('ssid', '-'), st.get('bssid', '-'), st.get('freq', '-'))
                log('wpa_state %s -> %s%s' % (last_state, state, extra))
                last_state = state
            if state == 'COMPLETED':
                not_completed_since = None
                ip = have_ipv4(iface)
                route = have_default_route(iface)
                if ip and route:
                    dhcp_wait_since = None
                    dhcp_retry_at = 0.0
                    if not udhcpc_running(iface):
                        # Keep a DHCP client around for renewals.
                        start_udhcpc(iface)
                        dhcp_wait_since = time.time()
                else:
                    running = udhcpc_running(iface)
                    if running:
                        if dhcp_wait_since is None:
                            dhcp_wait_since = time.time()
                        if time.time() - dhcp_wait_since > 25.0:
                            log('no lease %.0fs after udhcpc start -> retry' % (time.time() - dhcp_wait_since))
                            kill_udhcpc(iface)
                            dhcp_wait_since = None
                            dhcp_retry_at = time.time() + 5.0
                    elif time.time() >= dhcp_retry_at:
                        start_udhcpc(iface)
                        dhcp_wait_since = time.time()
            else:
                dhcp_wait_since = None
                dhcp_retry_at = 0.0
                if not_completed_since is None:
                    not_completed_since = time.time()
                down = time.time() - not_completed_since
                if down > 15.0 and (have_ipv4(iface) or udhcpc_running(iface)):
                    log('association lost for %.0fs -> flushing stale lease' % down)
                    kill_udhcpc(iface)
                    flush_addr(iface)
                if state in ('DISCONNECTED', 'INACTIVE') and time.time() - last_reassoc > 20.0:
                    last_reassoc = time.time()
                    run([WPA_CLI, '-i', iface, 'reassociate'], timeout=5)
        except Exception as e:
            log('watchdog error: %r' % (e,))
        time.sleep(5)
    return 0


if __name__ == '__main__':
    sys.exit(main())
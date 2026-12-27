#!/usr/bin/env python3
p = '/usr/local/sbin/switch-desktop'
lines = open(p).read().splitlines()
start = next(i for i, l in enumerate(lines) if l.strip() == 'subprocess.Popen([' and i > 120)
assert 'dbus-daemon' in lines[start + 1], lines[start:start + 8]
assert '--nofork' in lines[start + 1], lines[start:start + 8]
new = [
    '        subprocess.run(["dbus-daemon", "--session", "--fork",',
    '                        "--address=unix:path=/run/user/1000/bus"],',
    '                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)',
    '        time.sleep(0.5)',
]
lines[start:start + 6] = new
open(p, 'w').write('\n'.join(lines) + '\n')
print('bus launch fixed to single --fork')

#!/bin/bash
set -e
python3 - <<'PYEOF'
p='/sbin/muyu-init'
s=open(p).read()
anchor='chgrp video /dev/dri/card0 /dev/dri/renderD128 2>/dev/null || true'
assert anchor in s
if 'chmod 660 /dev/dri/card0' not in s:
    s=s.replace(anchor, anchor+'\nchmod 660 /dev/dri/card0 /dev/dri/renderD128 2>/dev/null || true', 1)
s=s.replace('/tmp/maliit.log /run/desktop-switch.lock',
            '/tmp/maliit.log /tmp/bridge-stderr.log /run/desktop-switch.lock', 1)
open(p,'w').write(s)
print('muyu-init updated')
PYEOF
printf 'KERNEL=="card0", MODE="0660", GROUP="video"\nKERNEL=="renderD128", MODE="0660", GROUP="video"\n' > /etc/udev/rules.d/99-muyu-drm.rules
chgrp video /dev/dri/card0 /dev/dri/renderD128
chmod 660 /dev/dri/card0 /dev/dri/renderD128
chown ygf:ygf /tmp/bridge-stderr.log
ls -l /dev/dri/
echo ===RESTART_DESKTOP===
pkill -f '/usr/local/sbin/switch-desktop' 2>/dev/null || true
pkill -f '/usr/local/sbin/start-plasma' 2>/dev/null || true
sleep 2
setsid /usr/local/bin/start-desktop </dev/null >/tmp/start-desktop-now.log 2>&1 &
sleep 18
echo ===PS===
ps -eo user,pid,args | grep -E 'kwin_wayland|plasmashell|muyu-kbd-auto|touch-kbd.py|muyu-lock-on-boot|switch-desktop' | grep -v grep | head -n 12
echo ===SWLOG===; tail -n 3 /tmp/switch-desktop.log
echo ===PLASMA_LOG===; tail -n 8 /tmp/plasma.log
echo ===LOCK===; DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus qdbus org.kde.screensaver /ScreenSaver GetActive 2>&1

#!/bin/bash
# Early runtime setup for systemd boot (replaces the non-systemd veryu-init preamble).
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
hostname muyu-linux 2>/dev/null || true
mkdir -p /run /run/sshd /dev/pts /tmp /var/lib/misc /run/user/1000
chown ygf:ygf /run/user/1000 2>/dev/null || true
chmod 700 /run/user/1000 2>/dev/null || true
chmod 666 /dev/uinput 2>/dev/null || true

# PAM's unix_chkpwd runs setgid shadow and must read /etc/shadow.
chgrp shadow /etc/shadow /etc/shadow- /etc/gshadow /etc/gshadow- 2>/dev/null || true
chmod 640 /etc/shadow /etc/shadow- /etc/gshadow /etc/gshadow- 2>/dev/null || true

# Wait for async DRM/SPI/input probe before fixing device ownership.
for i in $(seq 1 60); do [ -e /dev/dri/card0 ] && break; sleep 0.25; done
for i in $(seq 1 20); do ls /dev/input/event* >/dev/null 2>&1 && break; sleep 0.25; done

# Replay add events so systemd-udevd tags devices that appeared before it started.
for u in /sys/class/drm/*/uevent /sys/class/input/event*/uevent /sys/class/input/input*/uevent \
         /sys/class/backlight/*/uevent /sys/class/leds/*/uevent /sys/class/rfkill/*/uevent \
         /sys/class/video4linux/*/uevent /sys/class/sound/*/uevent /sys/class/misc/ir_spi/uevent \
         /sys/class/net/wlan0/uevent; do
    [ -w "$u" ] && echo add > "$u" 2>/dev/null || true
done
for i in $(seq 1 20); do [ -e /sys/class/net/wlp1s0 ] && break; sleep 0.25; done
for i in $(seq 1 40); do
    udevadm info --query=property --name=/dev/input/event2 2>/dev/null | grep -q '^ID_INPUT_TOUCHSCREEN=1$' && break
    sleep 0.25
done

chgrp video /dev/dri/card0 /dev/dri/renderD128 2>/dev/null || true
chmod 660 /dev/dri/card0 /dev/dri/renderD128 2>/dev/null || true
for ev in /dev/input/event*; do chgrp input "$ev" 2>/dev/null || true; chmod 660 "$ev" 2>/dev/null || true; done
for v in /dev/video* /dev/media* /dev/v4l-subdev*; do [ -e "$v" ] && chgrp video "$v" 2>/dev/null && chmod 660 "$v" 2>/dev/null; done
for b in /sys/class/backlight/*/brightness; do [ -e "$b" ] && chgrp video "$b" 2>/dev/null && chmod 660 "$b" 2>/dev/null; done
[ -e /dev/rfkill ] && chmod 664 /dev/rfkill 2>/dev/null || true
[ -e /dev/ir_spi ] && chgrp plugdev /dev/ir_spi 2>/dev/null && chmod 660 /dev/ir_spi 2>/dev/null || true
chown ygf:ygf /tmp/touch-kbd-buttons.json 2>/dev/null || true

for f in /tmp/switch-desktop.log /tmp/start-plasma.log /tmp/plasma.log /tmp/plasmashell.log \
         /tmp/kded5.log /tmp/fcitx5.log /tmp/panel-init.log /tmp/plasma-postsetup.log \
         /tmp/powerdevil.log /tmp/kbd-auto.log /tmp/muyu-kbd-auto.log /tmp/touch-kbd.log \
         /tmp/maliit.log /tmp/bridge-stderr.log /tmp/muyu-lock-on-boot.log \
         /run/desktop-switch.lock /run/current-desktop; do
    touch "$f" 2>/dev/null || true
    chown ygf:ygf "$f" 2>/dev/null || true
done
echo s2idle > /sys/power/mem_sleep 2>/dev/null || true

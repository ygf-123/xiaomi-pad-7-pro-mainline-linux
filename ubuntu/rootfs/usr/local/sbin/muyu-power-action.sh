#!/bin/bash
# Power actions for muyu non-systemd Linux (invoked by muyu-logind-bridge).
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
LOG=/tmp/muyu-power-action.log
echo "$(date '+%F %T') action=$1" >> "$LOG"
case "$1" in
    poweroff)
        sync
        echo o > /proc/sysrq-trigger
        ;;
    reboot)
        sync
        echo b > /proc/sysrq-trigger
        ;;
    suspend|hibernate)
        # Kernel deep suspend is unreliable on this port (WiFi phy0 power domain
        # aborts suspend/resume); emulate sleep as screen off + lock.  pwrkey-daemon
        # notices the externally blanked screen and wakes on touch or power key.
        sync
        for b in /sys/class/backlight/*/brightness; do
            echo 0 > "$b" 2>/dev/null || true
        done
        echo 0 > /sys/class/leds/nanosic::kbd_backlight/brightness 2>/dev/null || true
        runuser -u ygf -- env HOME=/home/ygf XDG_RUNTIME_DIR=/run/user/1000 \
            DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
            /usr/bin/qdbus org.kde.screensaver /ScreenSaver Lock >/dev/null 2>&1 || true
        echo "$(date '+%F %T') suspend emulated: screen off + lock" >> "$LOG"
        ;;
    *)
        echo "unknown action: $1" >> "$LOG"
        exit 1
        ;;
esac

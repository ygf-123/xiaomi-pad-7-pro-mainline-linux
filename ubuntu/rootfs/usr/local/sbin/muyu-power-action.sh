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
        # Backlight-only "fake sleep" (same as pwrkey-daemon idle blank):
        # panel and touch stay powered, no system s2idle/deep suspend, so touching
        # the screen immediately wakes via pwrkey-daemon. Guard against stacked
        # concurrent invocations from repeated menu/key events.
        exec 9>/run/muyu-fake-sleep.lock
        flock -n 9 || exit 0
        BL_FILE=/run/muyu-fake-sleep-bl
        CUR=$(cat /sys/class/backlight/ktz8866-backlight/brightness 2>/dev/null || echo 500)
        if [ "${CUR:-0}" -gt 0 ] 2>/dev/null; then
            echo "$CUR" > "$BL_FILE"
        fi
        for p in /sys/class/backlight/*/bl_power; do
            echo 0 > "$p" 2>/dev/null || true
        done
        for b in /sys/class/backlight/*/brightness; do
            echo 0 > "$b" 2>/dev/null || true
        done
        echo 0 > /sys/class/leds/nanosic::kbd_backlight/brightness 2>/dev/null || true
        echo "$(date '+%F %T') fake sleep: backlight blanked (touch wake active)" >> "$LOG"
        ;;
    *)
        echo "unknown action: $1" >> "$LOG"
        exit 1
        ;;
esac

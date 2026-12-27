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
    suspend)
        sync
        echo mem > /sys/power/state
        echo "$(date '+%F %T') suspend returned" >> "$LOG"
        ;;
    hibernate)
        sync
        echo disk > /sys/power/state
        echo "$(date '+%F %T') hibernate returned" >> "$LOG"
        ;;
    *)
        echo "unknown action: $1" >> "$LOG"
        exit 1
        ;;
esac

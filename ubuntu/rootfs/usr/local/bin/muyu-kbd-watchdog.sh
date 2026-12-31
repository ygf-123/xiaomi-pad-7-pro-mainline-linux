#!/bin/bash
# muyu-kbd-watchdog: auto-recover the Xiaomi magnetic keyboard when the
# WN8030 MCU hangs (attached but no kb status / no HID devices registered).
#
# Failure mode observed on muyu (2026-12-31): after resume the WN8030 MCU
# stops reporting attach status; re-attaching the keyboard does nothing and
# "Xiaomi Keyboard"/"Xiaomi Touchpad" input devices never appear.  Rebinding
# the i2c driver (unbind/bind) toggles the reset GPIO and reloads the RAM
# firmware, which always restores the keyboard.
#
# After each rebind the MiAuth daemon is restarted because it keeps an open
# fd to the old (now deleted) /dev/nanosic_auth misc device.

STATE=/run/muyu-kbd-watchdog.state
INTERVAL=30
BOOT_GRACE=90          # let the driver finish its deferred init after boot
RECHECK_FAST=60        # cooldown when chip says attached but HID is missing
COOLDOWN_DETACHED=600  # cooldown when chip reports detached (avoid churn)

log() { logger -t muyu-kbd-watchdog "$*"; }

kbd_present() {
	grep -q 'Name="Xiaomi Keyboard"' /proc/bus/input/devices
}

last_kb_status() {
	dmesg | grep 'nanosic_wn8030.*kb status st=' | tail -1 |
		sed -n 's/.*kb status st=0x\([0-9a-fA-F]*\).*/\1/p'
}

rebind() {
	log "rebinding nanosic_wn8030 (Xiaomi Keyboard HID missing)"
	echo 1-004c > /sys/bus/i2c/drivers/nanosic_wn8030/unbind 2>/dev/null
	sleep 1
	echo 1-004c > /sys/bus/i2c/drivers/nanosic_wn8030/bind 2>/dev/null
	last_rebind=$(date +%s)
	echo "$last_rebind" > "$STATE"
	sleep 8
	systemctl try-restart muyu-kbd-auth.service 2>/dev/null
	systemctl try-restart muyu-touchpad.service 2>/dev/null
	if kbd_present; then
		log "keyboard recovered, HID present"
	else
		log "after rebind: HID still missing, chip st=0x$(last_kb_status)"
	fi
}

last_rebind=0
[ -r "$STATE" ] && last_rebind=$(cat "$STATE" 2>/dev/null)

while true; do
	sleep "$INTERVAL"

	up=$(cut -d. -f1 /proc/uptime)
	[ "$up" -lt "$BOOT_GRACE" ] && continue
	kbd_present && continue

	now=$(date +%s)
	age=$((now - last_rebind))
	st=$(last_kb_status)
	if [ -n "$st" ]; then
		attached=$(( 0x$st & 0x3 ))
	else
		attached=-1   # chip never reported a status since boot/rebind
	fi

	if [ "$attached" -eq 3 ]; then
		# chip claims attached but no HID -> inconsistent state, fix fast
		[ "$age" -lt "$RECHECK_FAST" ] && continue
		rebind
	else
		# chip reports detached (or silent): rebind periodically anyway,
		# because a hung MCU can keep reporting a stale detached state
		# while the keyboard is physically attached
		[ "$age" -lt "$COOLDOWN_DETACHED" ] && continue
		rebind
	fi
done

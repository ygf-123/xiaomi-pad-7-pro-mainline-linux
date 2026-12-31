#!/bin/bash
# muyu-sleep-hooks.sh {pre|post}
# Non-systemd pre/post suspend hygiene for Xiaomi Pad 7 Pro (muyu), adapted
# from yym108's muyu-resume-watchdog.sh (GPL-2.0) for our standalone init:
#   - pre: cleanly power off BT and unbind 888000.serial (WCN7850 BT UART) so
#     hci_qca qca_suspend never hits -ETIMEDOUT or wedges IBS. If BT power-off
#     times out (controller busy/SSR), skip unbind (never unbind mid firmware
#     download -> D-state deadlock in hci_unregister_dev); kernel 0044 still
#     prevents system suspend abort in that case. Also stop Focus Pen bridge.
#   - post: async with flock serialization: rebind UART if we unbound it (never
#     unbind in post), power on hci0, restart Focus Pen bridge, and recover
#     dwc3 USB gadget NCM if UDC is not configured (keeps 172.16.42.1 SSH alive).

export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
SERDEV_NAME="888000.serial"
SERDEV_DRV="/sys/bus/platform/drivers/qcom_geni_serial"
FLAG_UNBOUND="/run/muyu-bt-unbound"
PEN_SCRIPT="/usr/local/bin/focus_pen_ble.py"

case "${1:-}" in
    pre)
        # Serialize pre hooks; if another pre/post is running, wait briefly.
        exec 9>/run/muyu-pre-suspend.lock
        flock -w 10 9 || exit 0
        # Also wait for any in-flight post-resume rebind/firmware download so we
        # never unbind 888000.serial while qca is mid-initialization.
        exec 8>/run/muyu-post-resume.lock
        flock -w 30 8 || exit 0

        # Stop Focus Pen BLE bridge cleanly before BT teardown.
        pkill -f "python3 $PEN_SCRIPT" 2>/dev/null || true

        # Only cleanly detach if hci0 currently has a valid BD address and is
        # not in the middle of firmware download.
        BT_BOUND=0
        [ -e "$SERDEV_DRV/$SERDEV_NAME" ] && BT_BOUND=1
        if [ "$BT_BOUND" = "1" ] && hciconfig hci0 2>/dev/null | grep -q "BD Address"; then
            if timeout 3 bluetoothctl power off >/dev/null 2>&1; then
                sleep 1
                echo "$SERDEV_NAME" > "$SERDEV_DRV/unbind" 2>/dev/null && touch "$FLAG_UNBOUND"
            else
                logger -t muyu-sleep "pre: BT power off timed out; skip unbind (0044 covers suspend)"
            fi
        fi
        sync
        ;;

    post)
        # Restore backlight synchronously before background recovery: s2idle
        # wake may consume the power key event before pwrkey-daemon sees it.
        #
        # Order matters: write brightness first and bl_power=0 last.  Writing
        # brightness while the backlight is still latched in FB_BLANK_POWERDOWN
        # re-blanks the panel, and a powerdown panel (bl_power=4) unprepares the
        # DRM panel -> the NT36532 panel_follower disables the touchscreen SPI
        # IRQ, so nothing on screen can wake the tablet again (observed 2026-12-31:
        # after wake the lock screen ignored touch, on-screen keyboard, and the
        # tray/launcher stopped repainting).
        if [ -r /run/muyu-fake-sleep-bl ]; then
            BL=$(cat /run/muyu-fake-sleep-bl)
            [ "${BL:-0}" -gt 0 ] 2>/dev/null || BL=500
            for b in /sys/class/backlight/*/brightness; do
                echo "$BL" > "$b" 2>/dev/null || true
            done
            for p in /sys/class/backlight/*/bl_power; do
                echo 0 > "$p" 2>/dev/null || true
            done
            # Make sure the connector is really On (KWin may still consider it
            # blanked); a single kscreen-doctor call is enough, failures are
            # non-fatal because pwrkey-daemon enforces this every tick anyway.
            if grep -q Off /sys/class/drm/card0/card0-DSI-1/dpms 2>/dev/null; then
                setpriv --reuid=1000 --regid=1000 --clear-groups --bounding-set=-all \
                    env HOME=/home/ygf USER=ygf LOGNAME=ygf \
                    XDG_RUNTIME_DIR=/run/user/1000 \
                    DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
                    WAYLAND_DISPLAY=wayland-0 DISPLAY=:0 QT_QPA_PLATFORM=wayland \
                    /usr/bin/kscreen-doctor --dpms on >/dev/null 2>&1 || true
            fi
        fi
        # Run synchronously inside muyu-resume.service (own cgroup: systemd-suspend
        # cleanup cannot kill this worker).
        (
                export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
                SERDEV_NAME="888000.serial"
                SERDEV_DRV="/sys/bus/platform/drivers/qcom_geni_serial"
                FLAG_UNBOUND="/run/muyu-bt-unbound"
                PEN_SCRIPT="/usr/local/bin/focus_pen_ble.py"

                exec 9>/run/muyu-post-resume.lock
                flock -n 9 || exit 0

                sleep 1

                # 1. Bluetooth UART rebind + power on (never unbind here).
                if [ -f "$FLAG_UNBOUND" ]; then
                    if [ ! -e "$SERDEV_DRV/$SERDEV_NAME" ]; then
                        echo "$SERDEV_NAME" > "$SERDEV_DRV/bind" 2>/dev/null || true
                    fi
                    rm -f "$FLAG_UNBOUND"
                fi

                # Wait up to 15s for hci0 to register after qca firmware init.
                for _i in $(seq 1 15); do
                    hciconfig hci0 2>/dev/null | grep -q "BD Address" && break
                    sleep 1
                done
                if hciconfig hci0 2>/dev/null | grep -q "BD Address"; then
                    timeout 5 bluetoothctl power on >/dev/null 2>&1 || \
                        timeout 3 hciconfig hci0 up >/dev/null 2>&1 || true
                else
                    logger -t muyu-sleep "post: hci0 did not reappear within 15s"
                fi

                # 2. Restart Focus Pen bridge.
                if ! pgrep -f "python3 $PEN_SCRIPT" >/dev/null 2>&1; then
                    if [ -x "$PEN_SCRIPT" ]; then
                        (setsid nohup python3 "$PEN_SCRIPT" >/tmp/focus-pen.log 2>&1 </dev/null &)
                    fi
                fi

                # 3. USB gadget NCM recovery (172.16.42.1 maintenance lifeline).
                if [ -d /sys/kernel/config/usb_gadget/g1 ]; then
                    ip link set usb0 up 2>/dev/null || true
                    ip addr show usb0 2>/dev/null | grep -q "172.16.42.1" || \
                        ip addr replace 172.16.42.1/24 dev usb0 2>/dev/null || true
                    UDC_STATE=$(cat /sys/class/udc/a600000.usb/state 2>/dev/null || echo "")
                    if [ -n "$UDC_STATE" ] && [ "$UDC_STATE" != "configured" ]; then
                        sleep 3
                        UDC_STATE=$(cat /sys/class/udc/a600000.usb/state 2>/dev/null || echo "")
                    fi
                    if [ -n "$UDC_STATE" ] && [ "$UDC_STATE" != "configured" ]; then
                        logger -t muyu-sleep "post: resetting dwc3-qcom gadget (UDC state=$UDC_STATE)"
                        UDC_DEV=$(cat /sys/kernel/config/usb_gadget/g1/UDC 2>/dev/null || echo "")
                        [ -z "$UDC_DEV" ] && UDC_DEV="a600000.usb"
                        echo "" > /sys/kernel/config/usb_gadget/g1/UDC 2>/dev/null || true
                        echo "a600000.usb" > /sys/bus/platform/drivers/dwc3-qcom/unbind 2>/dev/null || true
                        sleep 1
                        echo "a600000.usb" > /sys/bus/platform/drivers/dwc3-qcom/bind 2>/dev/null || true
                        sleep 1
                        echo "$UDC_DEV" > /sys/kernel/config/usb_gadget/g1/UDC 2>/dev/null || true
                        sleep 1
                        ip link set usb0 up 2>/dev/null || true
                        ip addr replace 172.16.42.1/24 dev usb0 2>/dev/null || true
                    fi
                fi
        ) >/tmp/muyu-post-resume.log 2>&1
        ;;
esac
exit 0

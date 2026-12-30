#!/bin/bash
# USB NCM ssh lifeline + legacy Wi-Fi watchdog cleanup under systemd.
# NetworkManager itself is started by NetworkManager.service.
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

pkill -f '^/usr/bin/python3 /usr/local/sbin/muyu-wifi-watchdog.py$' 2>/dev/null || true
for p in $(pgrep -x wpa_supplicant 2>/dev/null); do
    if tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -q '/etc/wpa_supplicant.conf'; then
        kill "$p" 2>/dev/null || true
    fi
done
if [ -e /sys/class/net/wlan0 ] && [ ! -e /sys/class/net/wlp1s0 ]; then
    echo add > /sys/class/net/wlan0/uevent 2>/dev/null || true
    for i in $(seq 1 20); do [ -e /sys/class/net/wlp1s0 ] && break; sleep 0.25; done
fi
mkdir -p /run/NetworkManager /run/wpa_supplicant
ip link set lo up 2>/dev/null || true
if [ -d /sys/class/net/usb0 ]; then
    ip link set usb0 up 2>/dev/null || true
    ip addr show dev usb0 2>/dev/null | grep -q '172.16.42.1/24' || \
        ip addr add 172.16.42.1/24 dev usb0 2>/dev/null || true
fi

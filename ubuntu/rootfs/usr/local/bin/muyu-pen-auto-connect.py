#!/usr/bin/env python3
"""Xiaomi Focus Pen attach -> BLE MAC discovery -> auto-connect daemon.

Watches PMIC pen_hall3 / pen_place_err. On magnetic attach (or manual trigger):
  1. If /etc/muyu/pen_mac already exists, immediately restart focus-pen-ble.service
     so the L2CAP ATT pressure/button link is re-established.
  2. Otherwise run a short BLE LE scan, discover the pen's advertising name/MAC,
     persist it to /etc/muyu/pen_mac and restart focus-pen-ble.service.
On detach the BLE link is intentionally kept (pen must be usable right after lifting).
"""
import os
import re
import subprocess
import time

SYSFS = "/sys/bus/auxiliary/devices/pmic_glink.power-supply.0"
MAC_FILE = "/etc/muyu/pen_mac"
TRIGGER_FILE = "/run/muyu-pen-connect-now"
LOG = "/tmp/muyu-pen-auto-connect.log"
PEN_HINTS = ("focus pen", "p81c", "xiaomi pen", "xiaomi focus", "pad pen",
             "小米焦点", "触控笔", "焦点笔")
MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except OSError:
        pass


def read_int(name, default=0):
    try:
        with open(f"{SYSFS}/{name}", encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return default


def valid_mac(mac):
    return bool(mac) and bool(MAC_RE.match(mac.strip())) and "xx" not in mac.lower()


def saved_mac():
    try:
        s = open(MAC_FILE, encoding="utf-8").read().strip().upper()
        return s if valid_mac(s) else None
    except OSError:
        return None


def bt_devices():
    try:
        out = subprocess.check_output(["bluetoothctl", "devices"],
                                      text=True, timeout=8, stderr=subprocess.DEVNULL)
    except Exception:
        return []
    res = []
    for line in out.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and valid_mac(parts[0]):
            res.append((parts[0].upper(), parts[1]))
    return res


def find_pen(devices):
    for addr, name in devices:
        low = name.lower()
        if any(h in low for h in PEN_HINTS) and "keyboard" not in low:
            return addr, name
    return None, None


def restart_bridge():
    subprocess.run(["systemctl", "restart", "focus-pen-ble.service"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False)


def connect(reason):
    mac = saved_mac()
    if mac:
        log(f"{reason}: reconnect saved MAC {mac}")
        restart_bridge()
        return True

    log(f"{reason}: no saved MAC, starting 20s BLE LE scan")
    try:
        scan = subprocess.Popen(["timeout", "20", "bluetoothctl", "scan", "le"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log(f"scan start failed: {e}")
        return False
    end = time.time() + 22
    found = False
    try:
        while time.time() < end:
            addr, name = find_pen(bt_devices())
            if addr:
                os.makedirs(os.path.dirname(MAC_FILE), exist_ok=True)
                with open(MAC_FILE, "w", encoding="utf-8") as f:
                    f.write(addr + "\n")
                log(f"discovered pen '{name}' ({addr}) -> wrote {MAC_FILE}")
                restart_bridge()
                found = True
                break
            time.sleep(1.0)
    finally:
        try:
            scan.terminate()
        except Exception:
            pass
    if not found:
        log("scan finished: pen not discovered (attach pen / press pen side button)")
    return found


def main():
    if not os.path.isdir(SYSFS):
        raise SystemExit(0)
    prev_attached = read_int("pen_hall3", 1) == 0
    prev_place_err = read_int("pen_place_err", 0)
    log(f"started: hall3={read_int('pen_hall3')} place_err={prev_place_err} saved_mac={saved_mac()}")
    while True:
        attached = read_int("pen_hall3", 1) == 0
        place_err = read_int("pen_place_err", 0)
        try:
            if os.path.exists(TRIGGER_FILE):
                os.unlink(TRIGGER_FILE)
                connect("manual")
            elif attached and not prev_attached:
                connect("attach")
            elif attached and prev_place_err != 0 and place_err == 0:
                connect("aligned")
            elif not attached and prev_attached:
                log("detached: keep BLE link active for immediate use")
        except Exception as e:
            log(f"loop error: {e!r}")
        prev_attached, prev_place_err = attached, place_err
        time.sleep(1.0)


if __name__ == "__main__":
    main()

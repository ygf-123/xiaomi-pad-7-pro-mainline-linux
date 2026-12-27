#!/usr/bin/env python3
# Watch for system resume from suspend (BOOTTIME jumps vs MONOTONIC) and
# recover Bluetooth serial controller (IRQ storm during geni_serial suspend
# can get IRQ disabled by kernel; serial rebind restores it reliably).
import os
import subprocess
import time

LOG = "/tmp/muyu-bt-resume.log"


def log(msg):
    try:
        with open(LOG, "a") as f:
            f.write(time.strftime("%F %T ") + msg + "\n")
    except Exception:
        pass


def bt_healthy():
    try:
        out = subprocess.run(
            ["hciconfig", "hci0"], capture_output=True, text=True, timeout=5
        ).stdout
        if "UP RUNNING" not in out:
            return False
        info = subprocess.run(
            ["btmgmt", "info"], capture_output=True, text=True, timeout=5
        ).stdout
        return "1 item" in info or "hci0:" in info
    except Exception:
        return False


def last_offset():
    # CLOCK_BOOTTIME (7) vs CLOCK_MONOTONIC (1)
    import ctypes
    import ctypes.util

    class Timespec(ctypes.Structure):
        _fields_ = [("tv_sec", ctypes.c_long), ("tv_nsec", ctypes.c_long)]

    lib = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")

    def clk(i):
        ts = Timespec()
        lib.clock_gettime(i, ctypes.byref(ts))
        return ts.tv_sec + ts.tv_nsec / 1e9

    return clk(7) - clk(1)


prev = last_offset()
log(f"started offset={prev:.2f}")
while True:
    time.sleep(3)
    cur = last_offset()
    delta = cur - prev
    prev = cur
    if delta > 2.0:
        log(f"resume detected (slept ~{delta:.1f}s), recovering bluetooth")
        time.sleep(3)
        subprocess.run(
            ["/usr/local/sbin/muyu-bt-start"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=45,
        )
        log(f"recovery done healthy={bt_healthy()}")

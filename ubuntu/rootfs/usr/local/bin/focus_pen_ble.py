#!/usr/bin/env python3
"""Xiaomi Focus Pen (P81c) BLE L2CAP ATT pressure & button bridge for NT36532.

Ubuntu / non-systemd hardened port of dualboot/focus_pen_ble.py:
- Zero external deps: speaks BLE ATT over AF_BLUETOOTH L2CAP CID=4 sockets.
- Never crashes on missing / placeholder MAC (repo default was XX:XX:...).
- MAC priority: argv[1] -> PEN_MAC env -> /etc/muyu/pen_mac -> BlueZ D-Bus lookup
  (Name/Alias contains "focus pen", "p81c", or paired name with "pen").
- Saves auto-discovered MAC back to /etc/muyu/pen_mac for direct reconnects.
- Survives OSError / BlueZ disconnects and resets pen_ble_state on disconnect.
"""
import ctypes
import errno
import os
import re
import select
import socket
import struct
import subprocess
import sys
import time

MAC_FILE = "/etc/muyu/pen_mac"
PEN_ALIAS = "Xiaomi Focus Pen"
SYSFS_PATH = "/sys/bus/spi/devices/spi0.0/pen_ble_state"

AF_BLUETOOTH = 31
SOCK_SEQPACKET = 5
BTPROTO_L2CAP = 0
SOL_BLUETOOTH = 274
BT_SECURITY = 4
BT_SECURITY_LOW = 1
BDADDR_LE_PUBLIC = 1
ATT_CID = 4

ATT_OP_EXCHANGE_MTU_REQ = 0x02
ATT_OP_WRITE_REQ = 0x12
ATT_OP_HANDLE_NOTIFY = 0x1B

CCCD_HANDLES = (0x002B, 0x002F, 0x0039, 0x003F, 0x0042)
PRESSURE_HANDLE = 0x002E
BUTTON_HANDLE = 0x002A

MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")
PEN_NAME_HINTS = ("focus pen", "p81c", "xiaomi pen", "pad pen", "xiaomi focus", "小米焦点", "触控笔", "焦点笔")

libc = ctypes.CDLL("libc.so.6", use_errno=True)


def valid_mac(mac):
    return bool(mac) and bool(MAC_RE.match(mac.strip())) and "xx" not in mac.lower()


def explicit_mac():
    cand = None
    if len(sys.argv) > 1:
        cand = sys.argv[1]
    cand = cand or os.environ.get("PEN_MAC", "")
    if valid_mac(cand):
        return cand.strip().upper()
    try:
        cand = open(MAC_FILE, encoding="utf-8").read().strip()
        if valid_mac(cand):
            return cand.upper()
    except OSError:
        pass
    return None


def discover_mac_from_bluez():
    """Read-only lookup of devices BlueZ already knows (no radio scan disruption)."""
    try:
        import dbus  # python3-dbus (installed for KWin/Plasma)
        bus = dbus.SystemBus()
        om = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
        objs = om.GetManagedObjects()
        candidates = []
        for path, ifaces in objs.items():
            d = ifaces.get("org.bluez.Device1")
            if not d:
                continue
            name = str(d.get("Name", ""))
            alias = str(d.get("Alias", ""))
            label = (name + " " + alias).lower()
            addr = str(d.get("Address", ""))
            if not valid_mac(addr):
                continue
            if any(h in label for h in PEN_NAME_HINTS):
                return addr.upper(), name or alias
            if bool(d.get("Paired", False)) and "pen" in label and "keyboard" not in label:
                candidates.append((addr.upper(), name or alias))
        if candidates:
            return candidates[0]
    except Exception as e:
        print(f"[focus-pen] bluez lookup: {e}", flush=True)
    return None, None


def resolve_mac():
    m = explicit_mac()
    if m:
        return m
    m, name = discover_mac_from_bluez()
    if m:
        try:
            os.makedirs(os.path.dirname(MAC_FILE), exist_ok=True)
            with open(MAC_FILE, "w", encoding="utf-8") as f:
                f.write(m + "\n")
        except OSError:
            pass
        print(f"[focus-pen] discovered pen via BlueZ: {name} ({m})", flush=True)
        return m
    return None


def mac_to_bytes(mac: str) -> bytes:
    return bytes(int(x, 16) for x in reversed(mac.split(":")))


def sockaddr_l2(mac_bytes: bytes, cid: int = ATT_CID, addr_type: int = BDADDR_LE_PUBLIC) -> bytes:
    return struct.pack("<HH6sHB", AF_BLUETOOTH, 0, mac_bytes, cid, addr_type)


def write_state(fd: int, pressure: int, buttons: int) -> None:
    try:
        os.pwrite(fd, f"{pressure} {buttons}\n".encode(), 0)
    except OSError:
        pass


def get_so_error(s_fd: int) -> int:
    err = ctypes.c_int(0)
    err_len = ctypes.c_uint(ctypes.sizeof(err))
    libc.getsockopt(s_fd, socket.SOL_SOCKET, socket.SO_ERROR,
                    ctypes.byref(err), ctypes.byref(err_len))
    return err.value


def run_once(sysfs_fd: int, mac: str) -> None:
    s_fd = libc.socket(AF_BLUETOOTH, SOCK_SEQPACKET, BTPROTO_L2CAP)
    if s_fd < 0:
        return
    pressure = 0
    buttons = 0
    try:
        src = sockaddr_l2(b"\x00" * 6)
        if libc.bind(s_fd, src, len(src)) < 0:
            return

        sec = struct.pack("<BB", BT_SECURITY_LOW, 0)
        libc.setsockopt(s_fd, SOL_BLUETOOTH, BT_SECURITY, sec, len(sec))

        os.set_blocking(s_fd, False)
        dst = sockaddr_l2(mac_to_bytes(mac))
        rc = libc.connect(s_fd, dst, len(dst))
        if rc < 0:
            err = ctypes.get_errno()
            if err != errno.EINPROGRESS:
                return
            _, w, _ = select.select([], [s_fd], [], 6.0)
            if not w or get_so_error(s_fd) != 0:
                return

        print(f"[focus-pen] connected to {mac} (native L2CAP ATT)", flush=True)
        dev_path = f"/org/bluez/hci0/dev_{mac.upper().replace(':', '_')}"
        subprocess.run(
            ["busctl", "set-property", "org.bluez", dev_path,
             "org.bluez.Device1", "Alias", "s", PEN_ALIAS],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False,
        )
        buf = ctypes.create_string_buffer(256)

        mtu_req = struct.pack("<BH", ATT_OP_EXCHANGE_MTU_REQ, 247)
        libc.send(s_fd, mtu_req, len(mtu_req), 0)
        if select.select([s_fd], [], [], 1.0)[0]:
            libc.recv(s_fd, buf, 256, 0)

        for h in CCCD_HANDLES:
            req = struct.pack("<BHH", ATT_OP_WRITE_REQ, h, 0x0001)
            libc.send(s_fd, req, len(req), 0)
            if select.select([s_fd], [], [], 0.6)[0]:
                libc.recv(s_fd, buf, 256, 0)

        write_state(sysfs_fd, 0, 0)
        idle_secs = 0
        while True:
            r, _, _ = select.select([s_fd], [], [], 5.0)
            if not r:
                # Link stays quiet when pen is idle; keep connection alive.
                idle_secs += 5
                if idle_secs >= 3600:
                    return
                continue
            idle_secs = 0
            n = libc.recv(s_fd, buf, 256, 0)
            if n <= 0:
                if n < 0 and ctypes.get_errno() in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR):
                    continue
                print(f"[focus-pen] disconnected from {mac}", flush=True)
                return
            raw = buf.raw[:n]
            if n >= 3 and raw[0] == ATT_OP_HANDLE_NOTIFY:
                hnd = struct.unpack_from("<H", raw, 1)[0]
                if hnd == PRESSURE_HANDLE and n >= 5:
                    pressure = min(8191, struct.unpack_from("<H", raw, 3)[0])
                    write_state(sysfs_fd, pressure, buttons)
                elif hnd == BUTTON_HANDLE and n >= 4:
                    code = raw[3]
                    buttons = 1 if code == 0x4E else (2 if code == 0x4B else (4 if code == 0x6E else 0))
                    write_state(sysfs_fd, pressure, buttons)
                    print(f"[focus-pen] button code=0x{code:02x} -> mask={buttons}", flush=True)
    except OSError as e:
        print(f"[focus-pen] socket error: {e}", flush=True)
    finally:
        write_state(sysfs_fd, 0, 0)
        try:
            libc.close(s_fd)
        except Exception:
            pass


def main() -> None:
    while not os.path.exists(SYSFS_PATH):
        time.sleep(1)
    sysfs_fd = os.open(SYSFS_PATH, os.O_WRONLY)
    mac = None
    connected_hint = False
    print("[focus-pen] bridge started (auto MAC + BlueZ lookup enabled)", flush=True)
    while True:
        try:
            m = explicit_mac() or mac or resolve_mac()
            if not m:
                if not connected_hint:
                    print(f"[focus-pen] no pen MAC yet; write MAC to {MAC_FILE} or press pen button to advertise", flush=True)
                    connected_hint = True
                time.sleep(5)
                continue
            mac = m
            connected_hint = False
            run_once(sysfs_fd, mac)
            time.sleep(2.0)
        except Exception as e:
            print(f"[focus-pen] loop exception: {e!r}", flush=True)
            write_state(sysfs_fd, 0, 0)
            time.sleep(3.0)


if __name__ == "__main__":
    main()

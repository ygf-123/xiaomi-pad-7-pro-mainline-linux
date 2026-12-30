#!/usr/bin/env python3
"""Lightweight Xiaomi Focus Pen Qi reverse-charging daemon for Muyu Linux.

State machine notes:
- The PMIC/ADSP auto-starts Qi reverse charging (reverse_chg_mode=1) as soon as
  the pen is placed on the coil, even if the magnetic hall sensor (pen_hall3)
  does not report "attached".  The daemon therefore never fights a running TX:
  it keeps TX on while there is real evidence of a pen (hall3, valid pen_soc,
  TX voltage/current or active reverse_chg_state) and only turns TX off after
  the pen has been absent for a few seconds.
- Writes to reverse_chg_mode are cached locally; the sysfs attribute is read
  back asynchronously over GLINK, so reading it right after a write returns a
  stale value and must never be used to report "charging".
- "charging" is only true when TX is on AND a pen is actually present.
- Writes JSON state to /run/muyu-pen-charger.json and serves
  127.0.0.1:18731/state and POST /mode?m=auto|on|off.
"""
import json
import os
import time
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

SYSFS = os.environ.get("MUYU_PEN_SYSFS",
                       "/sys/bus/auxiliary/devices/pmic_glink.power-supply.0")
STATE_FILE = os.environ.get("MUYU_PEN_STATE_FILE", "/run/muyu-pen-charger.json")
PID_FILE = "/run/muyu-pen-charger.pid"

ABSENT_GRACE_LOOPS = 3      # loops without any pen evidence before ending a session
FULL_HOLD_SEC = 15.0        # stay at >=100% this long before cutting TX
TX_OFF_SUPPRESS_SEC = 2.5   # ignore stale chg_mode==1 reads right after commanding off


class Charger:
    """Pure state machine; step(hw, now) -> (writes, snapshot)."""

    def __init__(self):
        self.mode = "auto"
        self.tx_on = False
        self.session = False
        self.done = False
        self.full_since = 0.0
        self.absent = 0
        self.last_soc = -1
        self.off_suppress_until = 0.0

    def reset_session(self):
        self.session = False
        self.done = False
        self.full_since = 0.0

    def step(self, hw, now=None):
        if now is None:
            now = time.monotonic()
        attached = (hw.get("hall3", 1) == 0)
        place_err = hw.get("place_err", 0)
        raw_soc = hw.get("pen_soc", 255)
        soc = raw_soc if 0 <= raw_soc <= 100 else -1
        chg_mode = hw.get("chg_mode", 0)
        chg_state = hw.get("chg_state", 2)
        vout = hw.get("tx_vout", 0)
        iout = hw.get("tx_iout", 0)
        writes = []

        if soc >= 0:
            self.last_soc = soc
            if soc < 100 and self.done:
                self.done = False  # pen was used again, allow a new charge session

        if self.mode == "off":
            self.tx_on = False
            self.reset_session()
            self.absent = 0
            if chg_mode != 0:
                writes.append(("reverse_chg_mode", 0))
                self.off_suppress_until = now + TX_OFF_SUPPRESS_SEC
            charging = False
        elif self.mode == "on":
            self.absent = 0
            if not self.tx_on:
                if chg_mode != 1:
                    writes.append(("reverse_chg_mode", 1))
                self.tx_on = True
                self.session = True
            elif chg_mode == 0 and now >= self.off_suppress_until:
                # hardware dropped TX on its own (no pen / EPT complete)
                self.tx_on = False
            charging = self.tx_on
        else:  # auto
            # Stale readback right after we commanded TX off: trust our command.
            if chg_mode == 1 and now < self.off_suppress_until:
                chg_mode = 0
                if not attached:
                    writes.append(("reverse_chg_mode", 0))
                    self.off_suppress_until = now + TX_OFF_SUPPRESS_SEC
            evidence = attached or soc >= 0 or vout > 1000 or chg_state in (0, 1, 3, 4)
            present = attached or soc >= 0 or (chg_mode == 1 and evidence)

            if not present:
                self.absent += 1
                if chg_mode == 0:
                    if self.tx_on and self.session and self.last_soc >= 100:
                        self.done = True  # full charge finished, pen lifted off the coil
                    self.tx_on = False
                if self.absent >= ABSENT_GRACE_LOOPS:
                    self.session = False
                    self.full_since = 0.0
                    if self.last_soc < 100:
                        self.done = False
                    if chg_mode != 0:
                        writes.append(("reverse_chg_mode", 0))
                        self.off_suppress_until = now + TX_OFF_SUPPRESS_SEC
                    self.tx_on = False
                charging = False
            else:
                self.absent = 0
                if chg_mode == 1:
                    self.tx_on = True
                    self.session = True
                elif self.tx_on:
                    # hardware stopped TX (pen full / removed / thermal)
                    self.tx_on = False
                    if self.session and not self.done:
                        self.done = True
                        self.full_since = 0.0
                        print(f"[pen-charger] HW stopped TX (pen_soc={soc}, state={chg_state})",
                              flush=True)
                if not self.tx_on and not self.done and place_err == 0 and (attached or soc >= 0):
                    writes.append(("reverse_chg_mode", 1))
                    self.tx_on = True
                    self.session = True
                    self.full_since = 0.0
                    print(f"[pen-charger] TX start reverse_chg_mode=1 "
                          f"(attached={attached}, pen_soc={soc})", flush=True)
                if self.tx_on and soc >= 100:
                    if self.full_since == 0.0:
                        self.full_since = now
                    elif now - self.full_since >= FULL_HOLD_SEC:
                        writes.append(("reverse_chg_mode", 0))
                        self.tx_on = False
                        self.done = True
                        self.full_since = 0.0
                        self.off_suppress_until = now + TX_OFF_SUPPRESS_SEC
                        print("[pen-charger] 100% cutoff TX off", flush=True)
                elif soc < 100:
                    self.full_since = 0.0
                charging = self.tx_on and evidence

        snap = {
            "attached": attached,
            "charging": bool(charging),
            "charge_done": bool(self.done),
            "pen_soc": self.last_soc,
            "tx_vout": vout,
            "tx_iout": iout,
            "reverse_chg_state": chg_state,
            "reverse_chg_mode": 1 if self.tx_on else 0,
            "place_err": place_err,
            "mode": self.mode,
        }
        return writes, snap


CHARGER = Charger()
lock = threading.Lock()


def read_int(name, default=0):
    try:
        with open(f"{SYSFS}/{name}") as f:
            return int(f.read().strip())
    except Exception:
        return default


def write_int(name, val):
    try:
        with open(f"{SYSFS}/{name}", "w") as f:
            f.write(f"{val}\n")
        return True
    except Exception as e:
        print(f"[pen-charger] write {name}={val} failed: {e}", flush=True)
        return False


def write_state(snap):
    try:
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(snap, f)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass


def read_hw():
    return {
        "hall3": read_int("pen_hall3", 1),
        "place_err": read_int("pen_place_err", 0),
        "pen_soc": read_int("pen_soc", 255),
        "chg_mode": read_int("reverse_chg_mode", 0),
        "chg_state": read_int("reverse_chg_state", 2),
        "tx_vout": read_int("tx_vout", 0),
        "tx_iout": read_int("tx_iout", 0),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        with lock:
            snap = dict(STATE)
        body = json.dumps(snap).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        q = parse_qs(urlparse(self.path).query)
        m = (q.get("m") or [""])[0]
        if m in ("auto", "on", "off"):
            with lock:
                CHARGER.mode = m
                CHARGER.reset_session()
                CHARGER.absent = 0
                if m == "off":
                    CHARGER.tx_on = False
                    CHARGER.off_suppress_until = time.monotonic() + TX_OFF_SUPPRESS_SEC
                    write_int("reverse_chg_mode", 0)
        self.send_response(204)
        self.end_headers()


STATE = {
    "attached": False, "charging": False, "charge_done": False,
    "pen_soc": -1, "tx_vout": 0, "tx_iout": 0,
    "reverse_chg_state": 2, "reverse_chg_mode": 0, "place_err": 0,
    "mode": "auto",
}


def loop():
    global STATE
    while True:
        hw = read_hw()
        now = time.monotonic()
        with lock:
            writes, snap = CHARGER.step(hw, now)
            STATE = snap
        for name, val in writes:
            write_int(name, val)
        write_state(snap)
        time.sleep(1.0)


if __name__ == "__main__":
    if not os.path.isdir(SYSFS):
        raise SystemExit(0)
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))
    srv = HTTPServer(("127.0.0.1", 18731), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    loop()

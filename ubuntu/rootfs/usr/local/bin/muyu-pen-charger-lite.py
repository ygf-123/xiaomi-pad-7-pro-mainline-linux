#!/usr/bin/env python3
"""Lightweight Xiaomi Focus Pen Qi reverse-charging daemon for non-systemd Muyu Linux.
Adapted from upstream muyu-pen-charger.py state machine (no KDE/D-Bus dependencies).
Writes JSON state to /run/muyu-pen-charger.json and serves 127.0.0.1:18731/state and POST /mode?m=auto|on|off.
"""
import json, os, time, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

SYSFS = "/sys/bus/auxiliary/devices/pmic_glink.power-supply.0"
STATE_FILE = "/run/muyu-pen-charger.json"
PID_FILE = "/run/muyu-pen-charger.pid"

lock = threading.Lock()
state = {
    "attached": False, "charging": False, "charge_done": False,
    "pen_soc": -1, "tx_vout": 0, "tx_iout": 0,
    "reverse_chg_state": 0, "reverse_chg_mode": 0, "place_err": 0,
    "mode": "auto",
}
session_triggered = False
full_since = 0.0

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

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_GET(self):
        body = json.dumps(state).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_POST(self):
        global session_triggered, full_since
        q = parse_qs(urlparse(self.path).query)
        m = (q.get("m") or [""])[0]
        if m in ("auto", "on", "off"):
            with lock:
                state["mode"] = m
                session_triggered = False
                full_since = 0.0
                if m == "off":
                    write_int("reverse_chg_mode", 0)
        self.send_response(204)
        self.end_headers()

def loop():
    global session_triggered, full_since
    while True:
        hall3 = read_int("pen_hall3", 1)
        attached = (hall3 == 0)
        place_err = read_int("pen_place_err", 0)
        pen_soc = read_int("pen_soc", 255)
        chg_mode = read_int("reverse_chg_mode", 0)
        with lock:
            mode = state["mode"]
            # pen_soc=255 means unknown/no pen data; never treat it as a valid 100% charge.
            if not (0 <= pen_soc <= 100):
                pen_soc = -1
            state.update({
                "attached": attached, "place_err": place_err, "pen_soc": pen_soc,
                "reverse_chg_state": read_int("reverse_chg_state", 0),
                "reverse_chg_mode": chg_mode,
                "tx_vout": read_int("tx_vout", 0), "tx_iout": read_int("tx_iout", 0),
            })

        if mode == "off" or (mode == "auto" and (not attached or place_err != 0)):
            session_triggered = False
            full_since = 0.0
            state["charge_done"] = False
            if chg_mode != 0:
                write_int("reverse_chg_mode", 0)
                print(f"[pen-charger] TX off (mode={mode}, attached={attached}, place_err={place_err})", flush=True)
        elif not session_triggered:
            session_triggered = True
            full_since = 0.0
            if chg_mode != 1:
                write_int("reverse_chg_mode", 1)
                print(f"[pen-charger] TX start reverse_chg_mode=1 (attached={attached}, pen_soc={pen_soc})", flush=True)
        elif chg_mode == 0:
            if not state["charge_done"]:
                state["charge_done"] = True
                print(f"[pen-charger] HW stopped TX (pen_soc={pen_soc}, state={state['reverse_chg_state']})", flush=True)
        elif 0 <= pen_soc <= 100:
            now = time.monotonic()
            if full_since == 0.0:
                full_since = now
            elif now - full_since >= 15.0:
                write_int("reverse_chg_mode", 0)
                state["charge_done"] = True
                print("[pen-charger] 100% cutoff TX off", flush=True)
        else:
            full_since = 0.0

        state["charging"] = (read_int("reverse_chg_mode", 0) == 1)
        try:
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(state, f)
            os.replace(tmp, STATE_FILE)
        except Exception:
            pass
        time.sleep(1.0)

if __name__ == "__main__":
    if not os.path.isdir(SYSFS):
        raise SystemExit(0)
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))
    srv = HTTPServer(("127.0.0.1", 18731), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    loop()

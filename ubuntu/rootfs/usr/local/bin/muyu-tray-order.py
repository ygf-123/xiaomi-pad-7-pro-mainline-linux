#!/usr/bin/env python3
"""Tiny local HTTP store for the muyu system tray icon order.

The Plasma 5.27 system tray QML (patched by muyu-tray-dnd.sh) keeps the
user-defined order / hidden list in memory only; it talks to this daemon
over loopback so the order survives plasmashell restarts:

    GET  /order  -> {"exists": bool, "shown": [...], "hidden": [...]}
    POST /order  <- {"shown": [...], "hidden": [...]}

Data file: /home/ygf/.config/muyu-tray-order.json
Listen:    127.0.0.1:38765
"""
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = os.environ.get("MUYU_TRAY_ORDER_FILE", "/home/ygf/.config/muyu-tray-order.json")
HOST = os.environ.get("MUYU_TRAY_ORDER_HOST", "127.0.0.1")
PORT = int(os.environ.get("MUYU_TRAY_ORDER_PORT", "38765"))


def clean_list(value):
    if not isinstance(value, list):
        return []
    return [x for x in value if isinstance(x, str) and x]


def load():
    try:
        with open(DATA, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {"exists": False, "shown": [], "hidden": []}
    except Exception as exc:  # corrupt file -> behave as if missing
        print(time.strftime("%H:%M:%S"), "load failed:", exc, flush=True)
        return {"exists": False, "shown": [], "hidden": []}
    if not isinstance(data, dict):
        return {"exists": False, "shown": [], "hidden": []}
    return {
        "exists": True,
        "shown": clean_list(data.get("shown")),
        "hidden": clean_list(data.get("hidden")),
    }


def save(payload):
    out = {"shown": clean_list(payload.get("shown")), "hidden": clean_list(payload.get("hidden"))}
    tmp = DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, DATA)
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "muyu-tray-order/1.0"

    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] != "/order":
            self._send(404, {"error": "not found"})
            return
        self._send(200, load())

    def do_POST(self):
        if self.path.split("?")[0] != "/order":
            self._send(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(length, 65536))
            payload = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError("body must be a JSON object")
            out = save(payload)
            print(time.strftime("%H:%M:%S"), "saved shown=%d hidden=%d" % (len(out["shown"]), len(out["hidden"])), flush=True)
            self._send(200, {"ok": True})
        except Exception as exc:
            print(time.strftime("%H:%M:%S"), "post failed:", exc, flush=True)
            self._send(400, {"ok": False, "error": str(exc)})

    def log_message(self, fmt, *args):
        pass


def main():
    ThreadingHTTPServer.allow_reuse_address = True
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(time.strftime("%H:%M:%S"), "muyu-tray-order listening on %s:%d file=%s" % (HOST, PORT, DATA), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())

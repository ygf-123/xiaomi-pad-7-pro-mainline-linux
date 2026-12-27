"""Local HTTP/HTTPS proxy for the tablet over USB NCM (supports CONNECT)."""
import http.server
import select
import socket
import socketserver
import subprocess

UPSTREAM_TIMEOUT = 60


class ProxyHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        url = self.path
        if not url.startswith('http'):
            self.send_response(400)
            self.end_headers()
            return
        try:
            p = subprocess.run(
                ['curl', '-sL', '--fail', '--noproxy', '*', '--max-time', str(UPSTREAM_TIMEOUT), url],
                capture_output=True)
            if p.returncode == 0 and p.stdout:
                self.send_response(200)
                ct = 'text/plain'
                if url.endswith('.deb'):
                    ct = 'application/octet-stream'
                elif 'Packages' in url or 'Translation' in url:
                    ct = 'application/octet-stream'
                self.send_header('Content-Type', ct)
                self.send_header('Content-Length', str(len(p.stdout)))
                self.end_headers()
                self.wfile.write(p.stdout)
            else:
                self.send_response(502)
                self.end_headers()
                self.wfile.write(('curl rc=%d' % p.returncode).encode())
        except Exception as e:
            try:
                self.send_response(502)
                self.end_headers()
                self.wfile.write(str(e).encode())
            except Exception:
                pass

    def do_CONNECT(self):
        try:
            host, _, port = self.path.rpartition(':')
            upstream = socket.create_connection((host, int(port)), timeout=20)
        except Exception:
            self.send_response(502)
            self.end_headers()
            return
        self.send_response(200, 'Connection Established')
        self.end_headers()
        client = self.connection
        try:
            while True:
                r, _, _ = select.select([client, upstream], [], [], 180)
                if not r:
                    break
                for s in r:
                    data = s.recv(65536)
                    if not data:
                        return
                    (upstream if s is client else client).sendall(data)
        except Exception:
            pass
        finally:
            try:
                upstream.close()
            except Exception:
                pass

    def log_message(self, *a):
        pass


class TS(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


TS(('0.0.0.0', 3129), ProxyHandler).serve_forever()

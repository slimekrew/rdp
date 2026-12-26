import sys, json, base64, time, traceback, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8123
KEY = sys.argv[2] if len(sys.argv) > 2 else "bench"
LOG = r"C:\shots\bench_proxy.log"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg) + "\n")
    except Exception:
        pass

class Handler(BaseHTTPRequestHandler):
    server_version = "bench-proxy/1.0"
    def log_message(self, fmt, *args):
        pass
    def _send(self, code, obj):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/health"):
            return self._send(200, {"ok": True, "port": PORT})
        return self._send(404, {"error": "not found"})
    def do_POST(self):
        try:
            if self.path.split("?")[0] != "/fetch":
                return self._send(404, {"error": "not found"})
            if self.headers.get("X-Key", "") != KEY:
                return self._send(403, {"error": "bad key"})
            n = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(n) if n > 0 else b"{}"
            spec = json.loads(raw.decode("utf-8"))
            url = spec["url"]
            method = (spec.get("method") or "GET").upper()
            headers = spec.get("headers") or {}
            data = base64.b64decode(spec["body_b64"]) if spec.get("body_b64") is not None else None
            timeout = float(spec.get("timeout") or 30)
            follow = spec.get("follow", True)
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            handlers = [] if follow else [NoRedirect()]
            opener = urllib.request.build_opener(*handlers)
            t0 = time.time()
            try:
                resp = opener.open(req, timeout=timeout)
                status = resp.status
                rheaders = {k.lower(): v for k, v in resp.headers.items()}
                body = resp.read()
            except urllib.error.HTTPError as e:
                status = e.code
                rheaders = {k.lower(): v for k, v in (e.headers or {}).items()}
                body = e.read()
            elapsed = int((time.time() - t0) * 1000)
            return self._send(200, {
                "status": status,
                "headers": rheaders,
                "body_b64": base64.b64encode(body).decode("ascii"),
                "len": len(body),
                "elapsed_ms": elapsed,
            })
        except Exception as e:
            log("ERR " + repr(e) + "\n" + traceback.format_exc())
            return self._send(500, {"error": str(e)})

if __name__ == "__main__":
    log("starting on port %s" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()

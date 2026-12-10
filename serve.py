"""Serve the VU code exploration page on the loopback interface."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "engine"))
from engine import compare, run
from inputs import object_with_keys, unique_pairs

FILES = {
    "/": ("web/code.html", "text/html"),
    "/code/": ("web/code.html", "text/html"),
    "/code/code.css": ("web/code.css", "text/css"),
    "/code/code.mjs": ("web/code.mjs", "text/javascript"),
    "/code/lab.mjs": ("web/lab.mjs", "text/javascript"),
    "/code/vendor-shim.js": ("web/vendor-shim.js", "text/javascript"),
    "/code/tracery.js": ("node_modules/tracery-grammar/tracery.js", "text/javascript"),
    "/code/catalog.json": ("web/catalog.json", "application/json"),
}
MAX_REQUEST_BYTES = 2 * 1024 * 1024
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def calculate(request):
    object_with_keys(request, ("data", "narrative"), ("before",))
    data, narrative = request["data"], request["narrative"]
    if "before" not in request:
        return {"result": run(data, narrative)}
    prior = request["before"]
    object_with_keys(prior, ("data", "narrative"))
    # JSON distinguishes boolean evidence from the numbers 0 and 1.
    if json.dumps(prior["data"], sort_keys=True) == json.dumps(data, sort_keys=True):
        comparison = compare(data, prior["narrative"], narrative)
    else:
        comparison = {
            "before": run(prior["data"], prior["narrative"]),
            "after": run(data, narrative),
            "data_changed": True,
        }
    return {"result": comparison["after"], "comparison": comparison}


def reject_constant(value):
    raise ValueError(f"JSON 不支持数值 {value}")


class CodeSite(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, *_):
        pass

    def trusted_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def send_content(self, content, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def send_json(self, value, status=200):
        payload = json.dumps(value, ensure_ascii=True, allow_nan=False).encode("utf-8")
        self.send_content(payload, "application/json", status)

    def do_GET(self):
        if not self.trusted_host():
            self.send_json({"error": "只能从本机地址打开 VU。"}, 403)
            return
        route = FILES.get(urlsplit(self.path).path)
        if route is None:
            self.send_json({"error": "没有这个页面。"}, 404)
            return
        filename, content_type = route
        self.send_content((ROOT / filename).read_bytes(), content_type)

    do_HEAD = do_GET

    def do_POST(self):
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        fetch_site = self.headers.get("Sec-Fetch-Site")
        if (not self.trusted_host() or (origin is not None and origin != f"http://{host}")
                or fetch_site not in (None, "same-origin")):
            self.send_json({"error": "这个计算入口只接受 VU 本机页面发起的请求。"}, 403)
            return
        if self.path != "/api/calculate":
            self.send_json({"error": "找不到这个计算入口。"}, 404)
            return
        if self.headers.get_content_type() != "application/json" or "Transfer-Encoding" in self.headers:
            self.send_json({"error": "计算输入需要使用 JSON。"}, 400)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_REQUEST_BYTES:
                raise ValueError("请选择较小的材料，单次计算输入上限为 2 MiB。")
            request = json.loads(self.rfile.read(length), object_pairs_hook=unique_pairs,
                                 parse_constant=reject_constant)
            self.send_json(calculate(request))
        except (ValueError, OverflowError, RecursionError, sqlite3.Error) as error:
            self.send_json({"error": f"无法重算。{error}"}, 400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not (ROOT / FILES["/code/tracery.js"][0]).is_file():
        parser.exit(1, "Install Tracery first with npm ci --ignore-scripts.\n")
    try:
        with sqlite3.connect(":memory:") as connection:
            connection.execute("CREATE VIRTUAL TABLE probe USING fts5(text, tokenize='trigram')")
        server = ThreadingHTTPServer(("127.0.0.1", args.port), CodeSite)
    except (sqlite3.Error, OSError, OverflowError) as error:
        parser.exit(1, f"VU needs SQLite FTS5 with trigram support and a free port. {error}\n")
    with server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

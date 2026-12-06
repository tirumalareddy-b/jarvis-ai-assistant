"""A tiny stand-in for Supabase's REST API (PostgREST) so the tests need no internet and no real project."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse


class FakeSupabase:
    def __init__(self, key="sb_secret_test_key_123456", tables=("chat_history", "command_log")):
        self.key = key
        self.tables = {name: [] for name in tables}
        self.requests = []                 # (method, path, headers) of every call
        self.fail = False                  # True = answer HTTP 500 to everything
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, code, body=None):
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _route(self):
                url = urlparse(self.path)
                outer.requests.append((self.command, url.path, {k.lower(): v for k, v in self.headers.items()}))
                if outer.fail:
                    return self._reply(500, {"message": "boom"})
                if self.headers.get("apikey") != outer.key:
                    return self._reply(401, {"message": "Invalid API key"})
                table = url.path.rsplit("/", 1)[-1]
                if not url.path.startswith("/rest/v1/") or table not in outer.tables:
                    return self._reply(404, {"code": "PGRST205", "message": f"Could not find the table 'public.{table}'"})
                rows = outer.tables[table]
                if self.command == "POST":
                    payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                    for row in payload:
                        row["id"] = len(rows) + 1
                        rows.append(row)
                    return self._reply(201)
                query = parse_qs(url.query)
                limit = int(query.get("limit", ["100"])[0])
                newest_first = list(reversed(rows)) if "id.desc" in query.get("order", [""])[0] else list(rows)
                return self._reply(200, newest_first[:limit])

            do_GET = do_POST = _route

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

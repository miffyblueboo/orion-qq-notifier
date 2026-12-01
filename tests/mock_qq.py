"""Loopback-only provider for protocol and integration tests. Never uses bot credentials."""
import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit

from qqnotifier.delivery import QQ


@contextmanager
def provider():
    calls = []
    replies = []

    class MockQQ(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/app/getAppAccessToken":
                status, result = 200, {"access_token": "test-only", "expires_in": 600}
            else:
                calls.append((self.path, self.headers.get("Authorization"), body))
                status, result = replies.pop(0) if replies else (200, {"id": "fixture-message"})
            data = json.dumps(result).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), MockQQ) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        class LocalQQ(QQ):
            @staticmethod
            def post(url, payload, token=None):
                local = f"http://127.0.0.1:{server.server_port}" + urlsplit(url).path
                return QQ.post(local, payload, token)

        try:
            yield LocalQQ("fixture-app", "fixture-secret"), calls, replies
        finally:
            server.shutdown()
            thread.join()

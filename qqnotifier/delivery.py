"""QQ REST transport and durable delivery receipts."""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Rejected(Exception):
    """The provider explicitly refused the message."""


class RetryLater(Exception):
    """No message was accepted by the provider."""


class QQ:
    def __init__(self, app_id: str, secret: str):
        self.app_id = app_id
        self.secret = secret
        self.token = ""
        self.expiry = 0.0
        self.lock = threading.Lock()

    @staticmethod
    def post(url, payload, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "QQBot " + token
        request = Request(url, json.dumps(payload, ensure_ascii=False).encode(), headers)
        with build_opener(NoRedirect).open(request, timeout=4) as response:
            if response.status != 200:
                raise ValueError("unconfirmed provider response")
            return json.load(response)

    def access_token(self):
        with self.lock:
            if time.monotonic() >= self.expiry:
                try:
                    result = self.post("https://bots.qq.com/app/getAppAccessToken",
                                       {"appId": self.app_id, "clientSecret": self.secret})
                    token = result["access_token"]
                    if not isinstance(token, str) or not token:
                        raise ValueError("missing access token")
                    self.expiry = time.monotonic() + max(0, int(result["expires_in"]) - 60)
                    self.token = token
                except Exception as exc:
                    raise RetryLater from exc
            return self.token

    def send(self, group: str, message: str):
        token = self.access_token()
        try:
            result = self.post(f"https://api.sgroup.qq.com/v2/groups/{group}/messages",
                               {"msg_type": 2, "markdown": {"content": message}}, token)
        except HTTPError as exc:
            if exc.code == 401:
                with self.lock:
                    if self.token == token:
                        self.expiry = 0
                raise RetryLater from exc
            if exc.code == 429:
                raise RetryLater from exc
            if 400 <= exc.code < 500 and exc.code != 408:
                raise Rejected from exc
            raise
        if not isinstance(result, dict) or not isinstance(result.get("id"), str) or not result["id"].strip():
            raise ValueError("unconfirmed send")
        return result["id"]


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS delivery (
                id TEXT PRIMARY KEY, digest TEXT NOT NULL, state TEXT NOT NULL, qq_message_id TEXT)""")
            columns = {row[1] for row in db.execute("PRAGMA table_info(delivery)")}
            if "qq_message_id" not in columns:
                db.execute("ALTER TABLE delivery ADD COLUMN qq_message_id TEXT")

    def connect(self):
        return sqlite3.connect(self.path, timeout=3)

    def claim(self, event: str, body: bytes, canonical: bytes) -> str:
        digest = hashlib.sha256(canonical).hexdigest()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT digest,state FROM delivery WHERE id=?", (event,)).fetchone()
            if row:
                if row[0] not in (digest, hashlib.sha256(body).hexdigest()):
                    return "conflict"
                if row[1] != "retry":
                    return "review" if row[1] == "sending" else row[1]
                db.execute("UPDATE delivery SET state='sending' WHERE id=?", (event,))
            else:
                db.execute("INSERT INTO delivery (id,digest,state) VALUES (?,?,'sending')", (event, digest))
        return "claimed"

    def finish(self, event: str, state: str, message_id: str | None):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE delivery SET state=?, qq_message_id=? WHERE id=?", (state, message_id, event))

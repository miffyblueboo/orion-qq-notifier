"""The receiver accepts only the configured internal group's signed events."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from http import HTTPStatus

from .delivery import Ledger, QQ, Rejected, RetryLater

EVENTS = {
    "orion.task.dispatched", "orion.task.batch", "orion.task.reassigned",
    "orion.task.comment", "orion.task.reminder", "orion.project.created",
    "orion.project.summary", "orion.inspection.reminder", "orion.field.assigned",
    "orion.field.reviewed",
}
MAX_BODY = 65536


class Receiver:
    def __init__(self, group: str, key: str, ledger: Ledger, qq: QQ):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", group) or len(key) < 32:
            raise ValueError("Set an internal group OpenID and a webhook secret of at least 32 characters")
        self.group = group
        self.key = key.encode()
        self.ledger = ledger
        self.qq = qq

    def handle(self, env):
        if env["PATH_INFO"] != "/webhooks/orion-task":
            return 404, {}
        if env["REQUEST_METHOD"] != "POST":
            return 405, {}
        length = env.get("CONTENT_LENGTH", "")
        if not re.fullmatch(r"[0-9]{1,6}", length) or not 0 < int(length) <= MAX_BODY:
            return 413, {}
        body = env["wsgi.input"].read(int(length))
        stamp = env.get("HTTP_X_WEBHOOK_TIMESTAMP", "")
        sig = env.get("HTTP_X_WEBHOOK_SIGNATURE_V2", "")
        if not re.fullmatch(r"[0-9]{1,11}", stamp) or abs(time.time() - int(stamp)) > 300:
            return 401, {}
        expected = hmac.new(self.key, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        if not re.fullmatch(r"[0-9a-f]{64}", sig) or not hmac.compare_digest(expected, sig):
            return 401, {}
        try:
            notice = json.loads(body)
        except (ValueError, UnicodeError, RecursionError):
            return 400, {}
        event = env.get("HTTP_X_REQUEST_ID", "")
        if not isinstance(notice, dict) or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", event):
            return 400, {}
        if notice.get("eventId") != event or not isinstance(notice.get("event_type"), str) or notice["event_type"] not in EVENTS:
            return 400, {}
        if notice.get("groupOpenid") != self.group:
            return 403, {}
        message = notice.get("message")
        if not isinstance(message, str) or not message.strip():
            return 400, {}
        state = self.ledger.claim(event, body, json.dumps(notice, sort_keys=True, ensure_ascii=True).encode())
        if state == "claimed":
            message_id = None
            try:
                message_id = self.qq.send(self.group, message)
                state = "delivered"
            except Rejected:
                state = "rejected"
            except RetryLater:
                state = "retry"
            except Exception:
                state = "review"
            self.ledger.finish(event, state, message_id)
        code = {"delivered": 200, "conflict": 409, "retry": 429, "rejected": 422}.get(state, 503)
        return code, {"status": state, "target": "qqbot", "delivery_id": event}

    def __call__(self, env, start_response):
        code, result = self.handle(env)
        data = json.dumps(result).encode()
        start_response(f"{code} {HTTPStatus(code).phrase}", [
            ("Content-Type", "application/json"), ("Content-Length", str(len(data)))])
        return [data]

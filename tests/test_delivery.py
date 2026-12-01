import hashlib
import hmac
import io
import json
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from mock_qq import provider
from qqnotifier.app import Receiver
from qqnotifier.delivery import Ledger


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "receipts.sqlite3"
        qq, self.calls, self.replies = self.enter_provider()
        self.receiver = Receiver("example-group", "x" * 32, Ledger(self.path), qq)
        self.notice = dict(eventId=str(uuid4()), event_type="orion.task.dispatched",
                           groupOpenid="example-group", message='<qqbot-at-user id="example-member" /> Task')

    def enter_provider(self):
        context = provider()
        values = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return values

    def submit(self, key=b"x" * 32, stamp=None, **changes):
        notice = {**self.notice, **changes}
        body = json.dumps(notice).encode()
        stamp = str(int(time.time()) if stamp is None else stamp)
        signature = hmac.new(key, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        return self.receiver.handle({"wsgi.input": io.BytesIO(body), "CONTENT_LENGTH": str(len(body)),
                                    "PATH_INFO": "/webhooks/orion-task", "REQUEST_METHOD": "POST",
                                    "HTTP_X_REQUEST_ID": notice["eventId"], "HTTP_X_WEBHOOK_TIMESTAMP": stamp,
                                    "HTTP_X_WEBHOOK_SIGNATURE_V2": signature})

    def test_active_markdown_and_durable_receipt(self):
        code, receipt = self.submit()
        self.assertEqual((code, receipt), (200, dict(status="delivered", target="qqbot", delivery_id=self.notice["eventId"])))
        self.receiver.ledger = Ledger(self.path)
        self.assertEqual(self.submit()[0], 200)
        self.assertEqual(self.submit(message="different")[0], 409)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT qq_message_id FROM delivery").fetchone(), ("fixture-message",))
        db.close()
        self.assertEqual(self.calls, [("/v2/groups/example-group/messages", "QQBot test-only",
                                      {"msg_type": 2, "markdown": {"content": self.notice["message"]}})])

    def test_upgrade_preserves_existing_receipt(self):
        body = json.dumps(self.notice).encode()
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TABLE delivery")
            db.execute("CREATE TABLE delivery (id TEXT PRIMARY KEY, digest TEXT NOT NULL, state TEXT NOT NULL)")
            db.execute("INSERT INTO delivery VALUES(?,?,'delivered')", (self.notice["eventId"], hashlib.sha256(body).hexdigest()))
        db.close()
        self.receiver.ledger = Ledger(self.path)
        self.assertEqual(self.submit()[0], 200)
        self.assertEqual(self.calls, [])

    def test_auth_and_group_before_delivery(self):
        for args, expected in [({"key": b"wrong"}, 401), ({"stamp": 1}, 401), ({"groupOpenid": "elsewhere"}, 403),
                               ({"event_type": "commercial.invoice"}, 400), ({"message": ""}, 400)]:
            with self.subTest(args=args):
                self.assertEqual(self.submit(**args)[0], expected)
        self.assertEqual(self.calls, [])

    def test_rate_limit_then_send(self):
        self.replies.append((429, {}))
        self.assertEqual(self.submit()[0], 429)
        self.assertEqual(self.submit()[0], 200)
        self.assertEqual(self.submit()[0], 200)
        self.assertEqual(len(self.calls), 2)

    def test_ambiguous_outcomes_and_rejection(self):
        for response, expected in [((503, {}), 503), ((408, {}), 503), ((202, {"id": "queued"}), 503),
                                   ((200, {}), 503), ((200, {"id": True}), 503), ((403, {}), 422)]:
            with self.subTest(response=response):
                self.notice["eventId"] = str(uuid4())
                self.replies.append(response)
                before = len(self.calls)
                self.assertEqual(self.submit()[0], expected)
                self.assertEqual(self.submit()[0], expected)
                self.assertEqual(len(self.calls), before + 1)

    def test_timeout_does_not_retry(self):
        with patch.object(self.receiver.qq, "send", side_effect=TimeoutError) as send:
            self.assertEqual(self.submit()[1]["status"], "review")
            self.assertEqual(self.submit()[1]["status"], "review")
            send.assert_called_once()

    def test_restart_before_recording_confirmation(self):
        with patch.object(self.receiver.ledger, "finish", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.submit()
        self.receiver.ledger = Ledger(self.path)
        self.assertEqual(self.submit()[1]["status"], "review")
        self.assertEqual(len(self.calls), 1)

    def test_concurrent_duplicates(self):
        with ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(lambda _: self.submit()[0], range(16)))
        self.assertIn(200, codes)
        self.assertTrue(set(codes) <= {200, 503})
        self.assertEqual(len(self.calls), 1)

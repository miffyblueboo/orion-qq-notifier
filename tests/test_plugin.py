import hashlib
import hmac
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from io import BytesIO

from hermes_plugin import register


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.commands = {}
        register(SimpleNamespace(register_command=lambda name, handler, description: self.commands.update({name: handler})))
        self.source = SimpleNamespace(chat_type="group", chat_id="example-group", user_id="example-member")
        self.code = "a" * 32
        self.env = patch.dict(os.environ, {"ORION_INTERNAL_GROUP": self.source.chat_id,
                              "ORION_BIND_URL": "https://orion.example.invalid/integration/qq/events",
                              "ORION_QQ_CALLBACK_SECRET": "k" * 32})
        self.env.start()
        self.addCleanup(self.env.stop)

    def invoke(self, text, **context):
        command, _, args = text.partition(" ")
        return self.commands[command[1:]](args, **{"platform": "qqbot", "source": self.source, **context})

    def test_event_metadata_and_signed_callback(self):
        with patch("hermes_plugin.build_opener") as opener:
            mock_response = opener.return_value.open.return_value.__enter__.return_value
            mock_response.status = 200
            mock_response.read.return_value = b'{"code":200}'
            self.assertEqual(self.invoke("/orion-bind " + self.code), "绑定成功。")
            request = opener.return_value.open.call_args.args[0]
            headers = dict((k.lower(), v) for k, v in request.header_items())
            expected = hmac.new(b"k" * 32, headers["x-webhook-timestamp"].encode() + b"." + request.data, hashlib.sha256)
            self.assertEqual(expected.hexdigest(), headers["x-webhook-signature-v2"])
            self.assertEqual(json.loads(request.data), {"code": self.code, "type": "bind",
                             "groupOpenid": self.source.chat_id, "memberOpenid": self.source.user_id})

    def test_wrong_group_platform_or_spoofed_arguments(self):
        with patch("hermes_plugin.build_opener") as opener:
            self.invoke("/orion-bind " + self.code, platform="terminal")
            self.invoke("/orion-bind " + self.code + " someone")
            self.source.chat_id = "wrong-room"
            self.invoke("/orion-bind " + self.code)
            self.source.chat_type = "dm"
            self.invoke("/orion-bind " + self.code)
            opener.assert_not_called()

    def test_used_or_expired_code_and_group_discovery(self):
        with patch("hermes_plugin.build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError("", 422, "", {}, BytesIO())
            self.assertIn("无效", self.invoke("/orion-bind " + self.code))
        self.assertIn(self.source.chat_id, self.invoke("/orion-group"))
        self.assertNotIn(self.source.chat_id, self.invoke("/orion-group fake"))

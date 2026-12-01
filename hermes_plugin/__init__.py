"""Install this directory as the orion-bind Hermes plugin."""
import hashlib
import hmac
import json
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def bind(raw_args, *, platform="", source=None):
    group = os.getenv("ORION_INTERNAL_GROUP", "")
    if (platform != "qqbot" or source is None or source.chat_type != "group"
            or not group or source.chat_id != group or not source.user_id):
        return "请在配置的项目内部群中使用绑定命令。"
    code = raw_args.strip()
    if not re.fullmatch(r"[a-f0-9]{32}", code):
        return "请从 Orion 项目详情生成绑定码，再发送 /orion-bind 绑定码。"
    url = os.getenv("ORION_BIND_URL", "")
    key = os.getenv("ORION_QQ_CALLBACK_SECRET", "")
    dest = urlsplit(url)
    if (len(key) < 32 or not dest.hostname or dest.username or dest.password or dest.query or dest.fragment
            or not (dest.scheme == "https" or dest.scheme == "http" and dest.hostname in {"127.0.0.1", "localhost", "::1"})):
        return "管理员尚未配置绑定回调。"
    body = json.dumps(dict(type="bind", groupOpenid=source.chat_id, memberOpenid=source.user_id, code=code)).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(key.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    req = Request(url, body, {"Content-Type": "application/json", "X-Webhook-Timestamp": stamp,
                              "X-Webhook-Signature-V2": signature})
    try:
        with build_opener(NoRedirect).open(req, timeout=5) as response:
            if response.status == 200 and json.load(response).get("code") == 200:
                return "绑定成功。"
    except HTTPError as exc:
        if exc.code == 422:
            return "绑定码无效或已过期，请在 Orion 中重新生成。"
    except (URLError, OSError, ValueError, AttributeError):
        pass
    return "未确认绑定结果，请在 Orion 中检查绑定状态。"


def group_id(raw_args, *, platform="", source=None):
    """Read the authenticated group identity during initial setup."""
    if platform == "qqbot" and source is not None and source.chat_type == "group" and not raw_args.strip():
        return "当前群 OpenID：" + source.chat_id
    return "请在需要配置的 QQ 群内发送 /orion-group。"


def register(ctx):
    ctx.register_command("orion-group", handler=group_id, description="查看当前群 OpenID")
    ctx.register_command("orion-bind", handler=bind, description="绑定当前 QQ 群成员到 Orion 账号")

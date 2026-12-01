import os
from pathlib import Path

from waitress import serve

from .app import Receiver
from .delivery import Ledger, QQ


def main():
    keys = ("ORION_INTERNAL_GROUP", "ORION_QQ_WEBHOOK_SECRET", "QQ_APP_ID", "QQ_CLIENT_SECRET")
    for key in keys:
        if not os.getenv(key, "").strip():
            raise SystemExit("Missing configuration: " + key)
    path = Path(os.environ.get("ORION_RECEIPTS_DB", "receipts.sqlite3"))
    app = Receiver(os.environ[keys[0]], os.environ[keys[1]], Ledger(path),
                   QQ(os.environ[keys[2]], os.environ[keys[3]]))
    serve(app, host=os.getenv("ORION_LISTEN_HOST", "127.0.0.1"),
          port=int(os.getenv("ORION_LISTEN_PORT", "8787")),
          max_request_body_size=65536, channel_timeout=30)


if __name__ == "__main__":
    main()

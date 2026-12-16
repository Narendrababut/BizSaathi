import os

# Must be set before app modules import settings/engine.
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["WA_APP_SECRET"] = "test-secret"
os.environ["WA_VERIFY_TOKEN"] = "test-verify"
os.environ["WA_ACCESS_TOKEN"] = ""
os.environ["TICK_TOKEN"] = "test-tick"
os.environ["RAZORPAY_WEBHOOK_SECRET"] = "rzp-test-secret"
os.environ["RAZORPAY_KEY_ID"] = ""
os.environ["ITEM_IMAGES_ENABLED"] = "false"  # no web lookups in tests
os.environ["OCR_ENABLED"] = "false"  # slow; tests/test_ocr.py switches it on
os.environ["AI_SHOP_DEFAULT"] = "true"  # shops in tests start with their AI switch on (tests/test_shop_ai.py: off)

from datetime import UTC, datetime  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.whatsapp.webhook import get_wa_client  # noqa: E402

# Thursday 10 Dec 2026, 11:00 IST
NOW = datetime(2026, 12, 10, 5, 30, tzinfo=UTC)


class FakeWA:
    """Records every outbound message instead of calling Meta."""

    def __init__(self):
        self.sent: list[tuple[str, dict]] = []
        self.uploads: list[tuple[str, bytes]] = []

    def send(self, to, message):
        self.sent.append((to, message))
        return {"messages": [{"id": f"wamid.out{len(self.sent)}"}]}

    def upload_media(self, data, filename, mime):
        self.uploads.append((filename, data))
        return f"media{len(self.uploads)}"

    def download_media(self, media_id):
        return b"OggS-fake-audio", "audio/ogg; codecs=opus"

    # helpers for assertions
    def to(self, wa_id):
        return [m for t, m in self.sent if t == wa_id]

    def texts(self, wa_id):
        return [m["text"]["body"] for m in self.to(wa_id) if m["type"] == "text"]

    def last_text(self, wa_id):
        m = self.to(wa_id)[-1]
        if m["type"] == "text":
            return m["text"]["body"]
        if m["type"] == "interactive":
            return m["interactive"]["body"]["text"]
        if m["type"] == "document":
            return m["document"]["caption"]
        return m["template"]["name"]


@pytest.fixture
def fake_wa():
    return FakeWA()


@pytest.fixture
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        yield s


@pytest.fixture
def client(fake_wa, db):
    app.dependency_overrides[get_wa_client] = lambda: fake_wa
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

import os

# Must be set before app modules import settings/engine.
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["WA_APP_SECRET"] = "test-secret"
os.environ["WA_VERIFY_TOKEN"] = "test-verify"
os.environ["WA_ACCESS_TOKEN"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.whatsapp.webhook import get_wa_client  # noqa: E402


class FakeWA:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send_text(self, to, body):
        self.sent.append((to, body))
        return {"messages": [{"id": f"wamid.out{len(self.sent)}"}]}


@pytest.fixture
def fake_wa():
    return FakeWA()


@pytest.fixture
def client(fake_wa):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_wa_client] = lambda: fake_wa
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

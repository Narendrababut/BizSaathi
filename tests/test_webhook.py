import hashlib
import hmac
import json

from sqlalchemy import select

from app.db import SessionLocal
from app.models import MessageLog


def _payload(msg_id="wamid.in1", sender="919876543210", text="hi"):
    return {
        "entry": [{"changes": [{"field": "messages", "value": {
            "messages": [{"id": msg_id, "from": sender, "type": "text", "text": {"body": text}}],
        }}]}]
    }


def _post(client, payload, secret="test-secret"):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/webhooks/whatsapp", content=raw,
                       headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_verify_ok_and_bad_token(client):
    q = {"hub.mode": "subscribe", "hub.verify_token": "test-verify", "hub.challenge": "123"}
    r = client.get("/webhooks/whatsapp", params=q)
    assert r.status_code == 200 and r.text == "123"
    q["hub.verify_token"] = "wrong"
    assert client.get("/webhooks/whatsapp", params=q).status_code == 403


def test_rejects_bad_signature(client, fake_wa):
    assert _post(client, _payload(), secret="wrong").status_code == 401
    assert fake_wa.sent == []


def test_inbound_logged_and_replied(client, fake_wa):
    assert _post(client, _payload()).status_code == 200
    assert fake_wa.sent and fake_wa.sent[0][0] == "919876543210"
    with SessionLocal() as s:
        rows = s.scalars(select(MessageLog).order_by(MessageLog.id)).all()
    assert [(r.direction, r.body) for r in rows][0] == ("in", "hi")
    assert rows[1].direction == "out" and rows[1].status == "sent"


def test_duplicate_message_processed_once(client, fake_wa):
    _post(client, _payload(msg_id="wamid.dup"))
    _post(client, _payload(msg_id="wamid.dup"))
    assert len(fake_wa.sent) == 1


def test_status_update(client, fake_wa):
    _post(client, _payload())
    status = {"entry": [{"changes": [{"field": "messages", "value": {
        "statuses": [{"id": "wamid.out1", "status": "delivered"}]}}]}]}
    _post(client, status)
    with SessionLocal() as s:
        row = s.scalar(select(MessageLog).where(MessageLog.wa_message_id == "wamid.out1"))
    assert row.status == "delivered"

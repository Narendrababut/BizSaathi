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
    # Unknown number -> onboarding starts with the business-type list
    assert fake_wa.to("919876543210")[0]["interactive"]["type"] == "list"
    with SessionLocal() as s:
        rows = s.scalars(select(MessageLog).order_by(MessageLog.id)).all()
    assert (rows[0].direction, rows[0].body) == ("in", "hi")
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


def test_tick_requires_token(client):
    assert client.post("/internal/tick").status_code == 403
    assert client.post("/internal/tick", headers={"X-Tick-Token": "wrong"}).status_code == 403
    r = client.post("/internal/tick", headers={"X-Tick-Token": "test-tick"})
    assert r.status_code == 200 and "jobs_done" in r.json()


def test_pay_page(client, db):
    from app.models import Business, Contact, PayLink

    b = Business(owner_wa_id="919000000009", name="Shop & Co", upi_vpa="shop@okaxis", onboarding_step="done")
    db.add(b)
    db.flush()
    c = Contact(business_id=b.id, name="Ramesh")
    db.add(c)
    db.flush()
    db.add(PayLink(token="tok123", business_id=b.id, contact_id=c.id, amount_paise=125050))
    db.commit()
    r = client.get("/pay/tok123")
    assert r.status_code == 200
    assert "upi://pay?pa=shop%40okaxis&amp;pn=Shop%20%26%20Co&amp;am=1250.50&amp;cu=INR" in r.text
    assert "Shop &amp; Co" in r.text and "₹1,250.50" in r.text and "<svg" in r.text
    assert client.get("/pay/nope").status_code == 404
    from datetime import timedelta

    from app.models import utcnow
    old = PayLink(token="tok-old", business_id=b.id, contact_id=c.id, amount_paise=100,
                  created_at=utcnow() - timedelta(days=31))
    db.add(old)
    db.commit()
    assert client.get("/pay/tok-old").status_code == 404

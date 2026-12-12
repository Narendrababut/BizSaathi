"""Every outbound message goes through here: it enforces the 24-hour rule and logs to message_log."""

import logging
from datetime import datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot import templates as T
from app.logsafe import mask
from app.models import Business, MessageLog, utcnow

log = logging.getLogger(__name__)
WINDOW = timedelta(hours=24)


class Sender(Protocol):
    def send(self, to: str, message: dict[str, Any]) -> dict[str, Any]: ...
    def upload_media(self, data: bytes, filename: str, mime: str) -> str: ...
    def download_media(self, media_id: str) -> tuple[bytes, str]: ...


class Outbox:
    def __init__(self, session: Session, sender: Sender, now: datetime | None = None):
        self.session, self.sender = session, sender
        self.now = now or utcnow()

    # ---- window ----
    def in_window(self, wa_id: str) -> bool:
        """True if this person messaged us in the last 24 h, so free-form messages are allowed."""
        last = self.session.scalar(
            select(MessageLog.created_at)
            .where(MessageLog.peer_wa_id == wa_id, MessageLog.direction == "in")
            .order_by(MessageLog.id.desc()).limit(1)
        )
        return last is not None and self.now - last < WINDOW

    # ---- free-form (inside the window only) ----
    def text(self, to: str, body: str, business_id: int | None = None) -> None:
        self._send(to, {"type": "text", "text": {"body": body[:4096], "preview_url": False}},
                   "text", body, business_id)

    def buttons(self, to: str, body: str, buttons: list[tuple[str, str]], business_id: int | None = None) -> None:
        msg = {"type": "interactive", "interactive": {
            "type": "button", "body": {"text": body[:1024]},
            "action": {"buttons": [{"type": "reply", "reply": {"id": i[:256], "title": t[:20]}}
                                   for i, t in buttons[:3]]},
        }}
        self._send(to, msg, "interactive", body, business_id)

    def menu(self, to: str, body: str, button: str, rows: list[tuple[str, str, str]],
             business_id: int | None = None) -> None:
        msg = {"type": "interactive", "interactive": {
            "type": "list", "body": {"text": body[:1024]},
            "action": {"button": button[:20], "sections": [{"title": "Choose", "rows": [
                {"id": i[:200], "title": t[:24], "description": d[:72]} for i, t, d in rows[:10]]}]},
        }}
        self._send(to, msg, "interactive", body, business_id)

    def document(self, to: str, data: bytes, filename: str, caption: str, business_id: int | None = None) -> None:
        media_id = self.sender.upload_media(data, filename, "application/pdf")
        msg = {"type": "document", "document": {"id": media_id, "filename": filename, "caption": caption[:1024]}}
        self._send(to, msg, "document", caption, business_id)

    # ---- templates (allowed any time, to opted-in people) ----
    def template(self, to: str, name: str, params: list[str], business_id: int | None = None,
                 lang: str = "en", url_suffix: str | None = None, quick_replies: list[str] | None = None,
                 document: tuple[bytes, str] | None = None, image: tuple[bytes, str] | None = None) -> None:
        spec = T.TEMPLATES[name]
        if len(params) != spec.params:
            raise ValueError(f"{name} needs {spec.params} params")
        comps: list[dict[str, Any]] = []
        if document:
            media_id = self.sender.upload_media(document[0], document[1], "application/pdf")
            comps.append({"type": "header", "parameters": [
                {"type": "document", "document": {"id": media_id, "filename": document[1]}}]})
        if image:
            media_id = self.sender.upload_media(image[0], image[1], "image/png")
            comps.append({"type": "header", "parameters": [{"type": "image", "image": {"id": media_id}}]})
        comps.append({"type": "body", "parameters": [{"type": "text", "text": p[:1000]} for p in params]})
        idx = 0
        if url_suffix is not None:
            comps.append({"type": "button", "sub_type": "url", "index": str(idx),
                          "parameters": [{"type": "text", "text": url_suffix}]})
            idx += 1
        for payload in quick_replies or []:
            comps.append({"type": "button", "sub_type": "quick_reply", "index": str(idx),
                          "parameters": [{"type": "payload", "payload": payload}]})
            idx += 1
        lang = spec.lang(lang)
        msg = {"type": "template", "template": {"name": name, "language": {"code": T.lang_code(lang)},
                                                "components": comps}}
        self._send(to, msg, "template", spec.render(params, lang), business_id, spec.category.lower())

    # ---- owner notifications: free-form if possible, template otherwise ----
    def notify_owner(self, business: Business, body: str) -> None:
        from app.bot import push  # phone notification too, if the owner turned alerts on (never raises)

        push.notify_owner(self.session, business, body, now=self.now)
        self.notify(business.owner_wa_id, body, business.id, business.language)

    def notify(self, wa_id: str, body: str, business_id: int | None, lang: str) -> None:
        """Free-form text inside the 24 h window, otherwise the owner_alert template (one line)."""
        if self.in_window(wa_id):
            self.text(wa_id, body, business_id)
        else:
            self.template(wa_id, "owner_alert", [body.replace("\n", " · ")[:900]], business_id, lang)

    def _send(self, to: str, msg: dict[str, Any], kind: str, body: str, business_id: int | None,
              category: str = "service") -> None:
        b = self.session.get(Business, business_id) if business_id else None
        if b is not None and b.paused and to != b.owner_wa_id:  # founder kill switch
            self.session.add(MessageLog(business_id=business_id, direction="out", peer_wa_id=to, kind=kind,
                                        body=body, status="blocked", category=category))
            self.session.flush()
            return
        status, wa_id = "sent", None
        try:
            res = self.sender.send(to, msg)
            wa_id = (res.get("messages") or [{}])[0].get("id")
        except Exception as e:  # noqa: BLE001 - log and keep going; one failed send must not break a batch
            log.exception("send to %s failed", mask(to))
            status, body = "failed", f"{body}\n[error: {e}]"
        self.session.add(MessageLog(
            business_id=business_id, direction="out", peer_wa_id=to, kind=kind, body=body,
            wa_message_id=None if not wa_id or wa_id == "dry-run" else wa_id, status=status, category=category,
        ))
        self.session.flush()
        if status == "failed":
            raise SendFailed(to)


class SendFailed(Exception):
    pass

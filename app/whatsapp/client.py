import logging
from typing import Any

import httpx

from app.config import Settings, get_settings

log = logging.getLogger(__name__)


class WhatsAppClient:
    """Thin wrapper over the WhatsApp Cloud API. In dry-run mode it logs instead of sending."""

    def __init__(self, settings: Settings | None = None, http: httpx.Client | None = None):
        self.s = settings or get_settings()
        self.http = http or httpx.Client(timeout=15)

    @property
    def _base(self) -> str:
        return f"https://graph.facebook.com/{self.s.wa_graph_version}/{self.s.wa_phone_number_id}"

    @property
    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.s.wa_access_token}"}

    def send(self, to: str, message: dict[str, Any]) -> dict[str, Any]:
        """message = {"type": ..., <type>: {...}} per the Cloud API."""
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **message}
        if self.s.wa_dry_run:
            log.info("WA dry-run send: %s", payload)
            return {"dry_run": True, "messages": [{"id": "dry-run"}]}
        r = self.http.post(f"{self._base}/messages", json=payload, headers=self._auth)
        r.raise_for_status()
        return r.json()

    def upload_media(self, data: bytes, filename: str, mime: str) -> str:
        if self.s.wa_dry_run:
            log.info("WA dry-run upload: %s (%d bytes)", filename, len(data))
            return "dry-run-media"
        r = self.http.post(
            f"{self._base}/media", headers=self._auth,
            data={"messaging_product": "whatsapp", "type": mime},
            files={"file": (filename, data, mime)},
        )
        r.raise_for_status()
        return r.json()["id"]

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        """Inbound media (voice notes): look up the short-lived URL, then fetch it with the same token."""
        if self.s.wa_dry_run:
            raise RuntimeError("cannot download media in dry-run mode")
        meta = self.http.get(f"https://graph.facebook.com/{self.s.wa_graph_version}/{media_id}", headers=self._auth)
        meta.raise_for_status()
        info = meta.json()
        if int(info.get("file_size") or 0) > 16 * 1024 * 1024:
            raise ValueError("media too large")
        r = self.http.get(info["url"], headers=self._auth)
        r.raise_for_status()
        return r.content, info.get("mime_type", "audio/ogg")

    # Convenience used by app/scripts/send_test.py
    def send_text(self, to: str, body: str) -> dict[str, Any]:
        return self.send(to, {"type": "text", "text": {"body": body, "preview_url": False}})

    def send_template(self, to: str, name: str, lang: str = "en_US",
                      components: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        template: dict[str, Any] = {"name": name, "language": {"code": lang}}
        if components:
            template["components"] = components
        return self.send(to, {"type": "template", "template": template})

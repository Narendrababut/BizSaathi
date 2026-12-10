import logging
from typing import Any

import httpx

from app.config import Settings, get_settings

log = logging.getLogger(__name__)


class WhatsAppClient:
    """Thin wrapper over the WhatsApp Cloud API. In dry-run mode it logs instead of sending."""

    def __init__(self, settings: Settings | None = None, http: httpx.Client | None = None):
        self.s = settings or get_settings()
        self.http = http or httpx.Client(timeout=10)

    @property
    def _url(self) -> str:
        return f"https://graph.facebook.com/{self.s.wa_graph_version}/{self.s.wa_phone_number_id}/messages"

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.s.wa_dry_run:
            log.info("WA dry-run send: %s", payload)
            return {"dry_run": True, "messages": [{"id": "dry-run"}]}
        r = self.http.post(
            self._url,
            json=payload,
            headers={"Authorization": f"Bearer {self.s.wa_access_token}"},
        )
        r.raise_for_status()
        return r.json()

    def send_text(self, to: str, body: str) -> dict[str, Any]:
        """Free-form text. Only allowed inside the 24-hour window opened by the recipient's message."""
        return self._post({
            "messaging_product": "whatsapp",
            "to": to,
            "type": "text",
            "text": {"body": body, "preview_url": False},
        })

    def send_template(
        self, to: str, name: str, lang: str = "en_US", params: list[str] | None = None
    ) -> dict[str, Any]:
        """Approved template message (required outside the 24-hour window)."""
        template: dict[str, Any] = {"name": name, "language": {"code": lang}}
        if params:
            template["components"] = [
                {"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}
            ]
        return self._post(
            {"messaging_product": "whatsapp", "to": to, "type": "template", "template": template}
        )

"""Message templates submitted to Meta for approval (see TEMPLATES.md). Fixed, checked text only:
these carry money amounts, so they are never generated or translated by AI at send time."""

import re
from dataclasses import dataclass, field

LANG_CODES = {"en": "en", "hi": "hi", "ta": "ta", "te": "te", "mr": "mr", "gu": "gu", "bn": "bn", "kn": "kn",
              "ml": "ml", "pa": "pa", "or": "or"}


def lang_code(lang: str) -> str:
    return LANG_CODES.get(lang, "en")


@dataclass(frozen=True)
class Template:
    category: str  # UTILITY | MARKETING | AUTHENTICATION
    body: str  # with {{1}}..{{n}}
    buttons: list[str] = field(default_factory=list)  # human description for TEMPLATES.md
    header: str | None = None

    @property
    def params(self) -> int:
        return len(set(re.findall(r"\{\{(\d+)\}\}", self.body)))

    def render(self, params: list[str]) -> str:
        return re.sub(r"\{\{(\d+)\}\}", lambda m: params[int(m.group(1)) - 1], self.body)


TEMPLATES: dict[str, Template] = {
    "payment_reminder": Template(
        "UTILITY",
        "Namaste {{1}}, this is a reminder from {{2}}. Your pending balance is {{3}}. "
        "Tap Pay now to pay by UPI. Reply STOP to stop these reminders.",
        buttons=["URL 'Pay now' -> https://<domain>/pay/{{1}}", "Quick reply 'I have paid'",
                 "Quick reply 'Will pay later'"],
    ),
    "bill_document": Template(
        "UTILITY",
        "Namaste {{1}}, here is your bill no. {{2}} from {{3}} for {{4}}. Reply STOP to stop bills on WhatsApp.",
        header="DOCUMENT",
    ),
    "owner_alert": Template(
        "UTILITY",
        "BizSaathi update for your business: {{1}}",
    ),
}

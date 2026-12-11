"""Regenerate TEMPLATES.md from app/bot/templates.py:  python -m app.scripts.templates_md"""

from pathlib import Path

from app.bot.templates import TEMPLATES
from app.i18n import NAMES

SAMPLES = {
    "login_code": ["482913"],
    "promo_offer": ["Sri Lakshmi Stores", "Diwali sweets 10% off till Sunday.", "123456"],
    "payment_reminder": ["Ramesh", "Sri Lakshmi Stores", "₹1,250"],
    "payment_reminder_firm": ["Ramesh", "Sri Lakshmi Stores", "₹1,250"],
    "reorder_nudge": ["Ramesh", "Sri Lakshmi Stores"],
    "thanks_review": ["Ramesh", "Sri Lakshmi Stores", "https://g.page/r/sri-lakshmi/review"],
    "bill_document": ["Ramesh", "12", "Sri Lakshmi Stores", "₹300"],
    "owner_alert": ["Ramesh promised to pay ₹500 by 13 Dec."],
    "price_list": ["Balaji Agencies", "Rice 25kg ₹1,150 · Sugar 50kg ₹2,100"],
}

HEAD = """# WhatsApp message templates to submit to Meta

Generated from `app/bot/templates.py` by `python -m app.scripts.templates_md`; edit the code, not this file.
Submit each template once per language in WhatsApp Manager → Message templates, with the same name.
Variable order must match exactly. Replace `<domain>` with the production URL.

**Hindi, Tamil and Telugu texts are drafts: have a native speaker check them before submitting.**
If Meta rejects `owner_alert` (almost all variable), split it into specific templates and update
`Outbox.notify`.
"""


def main() -> None:
    out = [HEAD]
    for name, t in TEMPLATES.items():
        out.append(f"\n## {name} ({t.category.title()})")
        if t.header:
            out.append(f"Header: {t.header.title()}")
        out.append(f"Sample values: {', '.join(f'`{v}`' for v in SAMPLES[name])}\n")
        for lang, body in t.bodies.items():
            out.append(f"**{NAMES[lang]}** (`{lang}`)\n> {body}\n")
            for b in t.buttons.get(lang, []):
                out.append(f"- Button: {b}")
            if t.buttons.get(lang):
                out.append("")
    Path("TEMPLATES.md").write_text("\n".join(out), encoding="utf-8")
    print("TEMPLATES.md written")


if __name__ == "__main__":
    main()

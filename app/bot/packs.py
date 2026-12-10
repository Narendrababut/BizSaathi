"""Segment packs: which features each business type gets, and the help text that teaches them."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Pack:
    key: str
    label: str
    available: bool  # full pack launched? Others get the shared credit book + reminders meanwhile.
    help: str


CORE_HELP = (
    "*Credit book*\n"
    "• *Ramesh 500* — Ramesh took ₹500 on credit (add a note: _Ramesh 500 rice_)\n"
    "• *Ramesh paid 200* — Ramesh paid ₹200\n"
    "• *Ramesh* — Ramesh's account\n"
    "• *dues* — everyone who owes you\n"
    "• *undo* — cancel your last entry\n"
    "\n*Customers*\n"
    "• *add Ramesh 9876543210* — save a number (only customers who agreed to get WhatsApp reminders). "
    "You can also share a contact card here.\n"
    "• *limit Ramesh 5000* — set a credit limit\n"
    "\n*Reminders and payments*\n"
    "• *upi yourname@okaxis* — your UPI ID for payment links\n"
    "• *remind Ramesh* — send a reminder with a UPI link now (or _remind Ramesh tomorrow 10am_)\n"
    "• *Ramesh will pay on 20 dec* — track a promise; I'll follow up that day\n"
    "• *remind me tomorrow 10am call supplier* — a reminder for you\n"
    "\n*Bills*\n"
    "• *bill Ramesh: rice 2x60, oil 180* — PDF bill, added to Ramesh's credit "
    "(end with *paid* if already paid)\n"
    "\n• *summary* — today's totals (also sent every evening at 8 pm)"
)

PACKS = {
    "retail": Pack("retail", "Retail shop", True, CORE_HELP),
    "wholesale": Pack("wholesale", "Wholesaler", False, CORE_HELP),
    "real_estate": Pack("real_estate", "Real-estate agent", False, CORE_HELP),
    "clinic": Pack("clinic", "Hospital / clinic", False, CORE_HELP),
}

TYPE_WORDS = {
    "retail": ("1", "retail", "shop", "store", "kirana", "dukan", "dukaan"),
    "wholesale": ("2", "wholesale", "wholesaler", "distributor", "trader"),
    "real_estate": ("3", "real estate", "realestate", "property", "broker", "agent"),
    "clinic": ("4", "clinic", "hospital", "doctor", "nursing home"),  # not "medical": medical shops are retail
}


def match_type(text: str) -> str | None:
    t = text.lower().strip()
    if t.startswith("seg:") and t[4:] in PACKS:
        return t[4:]
    for key, words in TYPE_WORDS.items():
        if t in words or any(w in t for w in words if len(w) > 2):
            return key
    return None

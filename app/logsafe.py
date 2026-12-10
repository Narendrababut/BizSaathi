"""Keep personal data out of logs (DPDP): phone numbers are logged as their last 4 digits only."""


def mask(wa_id: str | None) -> str:
    return f"…{wa_id[-4:]}" if wa_id else "?"

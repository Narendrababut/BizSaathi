"""Local demo data for trying the web app: python -m app.scripts.demo
Creates "Demo Kirana Store" (owner 9000000001, password Demo@2026) with customers, dues, a promise and
enquiries in the local
database (DATABASE_URL, default bizsaathi.db). Safe to run again: it does nothing if the shop exists.
Never run against staging/production."""

from datetime import timedelta

from sqlalchemy import select

from app.accounts.passwords import hash_password
from app.config import get_settings
from app.db import SessionLocal, init_db
from app.engines import credit, leads
from app.models import Business, Contact, PaymentPromise, User, utcnow

OWNER = "919000000001"
PASSWORD = "Demo@2026"  # nosec B105 - local demo account only


def main() -> None:
    if get_settings().env != "dev":
        raise SystemExit("Demo data is for local dev only.")
    init_db()
    now = utcnow()
    with SessionLocal() as db:
        b = db.scalar(select(Business).where(Business.owner_wa_id == OWNER))
        if b is None:
            b = _shop(db, now)
        _growth_examples(db, b, now)
        if db.scalar(select(User).where(User.mobile == OWNER)) is None:
            u = User(name="Demo Owner", mobile=OWNER, mobile_verified_at=now, password_hash=hash_password(PASSWORD))
            db.add(u)
            db.flush()
            b.owner_user_id = u.id
        db.commit()
    print(f"Demo shop ready. Log in at http://localhost:8000/login with 9000000001 and password {PASSWORD}.")


def _growth_examples(db, b, now) -> None:
    """A regular customer due for their usual order today and one who stopped coming (added once)."""
    if db.scalar(select(Contact).where(Contact.business_id == b.id, Contact.name == "Meena")):
        return
    meena = credit.create_contact(db, b, "Meena", "919866666666", "owner_attested")
    for days_ago in (30, 20, 10):
        credit.add_entry(db, b, meena, "credit", 40000, "monthly groceries", at=now - timedelta(days=days_ago))
        credit.add_entry(db, b, meena, "payment", 40000, None, at=now - timedelta(days=days_ago - 1))
    gopal = credit.create_contact(db, b, "Gopal", "919877777777", "owner_attested")
    credit.add_entry(db, b, gopal, "credit", 90000, "groceries", at=now - timedelta(days=45))
    credit.add_entry(db, b, gopal, "payment", 90000, None, at=now - timedelta(days=40))
    lead = leads.add(db, b, "Divya", "919888888888", "Diwali sweets offer", now + timedelta(days=1))
    lead.source = "promo"


def _shop(db, now) -> Business:
    b = Business(owner_wa_id=OWNER, name="Demo Kirana Store", city="Madurai", segment="retail",
                 onboarding_step="done", upi_vpa="demo@okaxis", trial_ends_at=now + timedelta(days=14))
    db.add(b)
    db.flush()
    rows = [("Ramesh Kumar", "9811111111", [(70, 1200), (40, 800)], 500),
            ("Suresh", "9822222222", [(45, 2500)], 0),
            ("Lakshmi", "9833333333", [(10, 650), (3, 300)], 650),
            ("Anwar", None, [(2, 450)], 0)]
    for name, phone, credits, paid in rows:
        c = credit.create_contact(db, b, name, credit.normalize_phone(phone) if phone else None,
                                  "owner_attested" if phone else None)
        for days_ago, rupees in credits:
            credit.add_entry(db, b, c, "credit", rupees * 100, "groceries", at=now - timedelta(days=days_ago))
        if paid:
            credit.add_entry(db, b, c, "payment", paid * 100, None, at=now - timedelta(hours=3))
        if name == "Suresh":
            db.add(PaymentPromise(business_id=b.id, contact_id=c.id, due_at=now, balance_at_promise_paise=250000))
    leads.add(db, b, "Priya", "919844444444", "Wants monthly grocery delivery", now - timedelta(hours=1))
    leads.add(db, b, "Kiran", "919855555555", "Asked rice 25kg price", now + timedelta(days=2))
    return b


if __name__ == "__main__":
    main()

"""Test shops for the virtual shopkeepers (`vusers/`): made-up shops, one per persona, each with an owner login and a
staff login, so the virtual users can sign in with a password like a real shop would.

    python -m app.scripts.virtual_shops seed [--password PW]     # make (or reset the password of) the test shops
    python -m app.scripts.virtual_shops list                     # show them


Writes to the database in DATABASE_URL. Founder rules (2026-12-19):
- Only for local, CI, staging or pilot databases. Refused when ENV is prod/production or when WhatsApp sending is
  set up (WA_ACCESS_TOKEN): virtual users must never message anyone.
- Every test shop is clearly marked: name starts with "[TEST]", signup_source "virtual_user", owner mobiles in the
  999990xxxx block. These are not Google accounts and not Play testers: they never count towards Play's closed test.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass

from sqlalchemy import select

MOBILE_BLOCK = "91999990"  # + 4 digits: 9199999000xx owners, 9199999001xx staff
SOURCE = "virtual_user"
PREFIX = "[TEST] "


@dataclass(frozen=True)
class Shop:
    key: str
    name: str
    city: str
    segment: str
    language: str
    state: str  # GST state code
    gst: bool  # regular GST dealer (GSTIN made up with a valid check character)


SHOPS = [
    Shop("ta_hardware", "Murugan Hardwares", "Madurai", "retail", "ta", "33", True),
    Shop("hi_kirana", "Sharma Kirana Store", "Jaipur", "retail", "hi", "08", False),
    Shop("en_electrical", "Lakshmi Electricals", "Bengaluru", "wholesale", "en", "29", True),
    Shop("te_gas", "Sri Sai Refrigeration", "Hyderabad", "wholesale", "te", "36", True),
]


def owner_mobile(i: int) -> str:
    return f"{MOBILE_BLOCK}00{i:02d}"


def staff_mobile(i: int) -> str:
    return f"{MOBILE_BLOCK}01{i:02d}"


def made_up_gstin(state: str, i: int) -> str:
    from app.engines import gst

    first14 = f"{state}AAVPT{1000 + i:04d}Q1Z"
    return first14 + gst.gstin_checksum(first14)


def refuse_unsafe() -> str | None:
    from app.config import get_settings

    s = get_settings()
    env = (os.environ.get("ENV") or getattr(s, "env", "") or "").lower()
    if env in ("prod", "production"):
        return "refused: ENV is production"
    if (os.environ.get("WA_ACCESS_TOKEN") or getattr(s, "wa_access_token", "")):
        return "refused: WhatsApp sending is set up here (WA_ACCESS_TOKEN); virtual users must never message anyone"
    return None


def seed(password: str) -> list[dict]:
    from app.accounts import service as acc
    from app.accounts.passwords import hash_password
    from app.db import SessionLocal
    from app.models import Business, StaffUser, User, utcnow

    now = utcnow()
    out = []
    with SessionLocal() as db:
        for i, shop in enumerate(SHOPS, 1):
            mob, smob = owner_mobile(i), staff_mobile(i)
            user = db.scalar(select(User).where(User.mobile == mob))
            if user is None:
                user = User(mobile=mob, name=f"Virtual owner {i}", language=shop.language)
                db.add(user)
            user.mobile_verified_at = user.mobile_verified_at or now
            user.password_hash = hash_password(password)
            db.flush()
            b = db.scalar(select(Business).where(Business.owner_wa_id == mob))
            if b is None:
                b = acc.create_business(db, user, PREFIX + shop.name, shop.city, shop.segment, now)
            b.name, b.language, b.signup_source, b.signup_tag = PREFIX + shop.name, shop.language, SOURCE, shop.key
            b.state_code = shop.state
            if shop.gst:
                b.gstin, b.gst_scheme = made_up_gstin(shop.state, i), "regular"
            else:
                b.gstin, b.gst_scheme = None, "unregistered"
            b.upi_vpa = b.upi_vpa or f"vtest{i}@upi"
            staff_user = db.scalar(select(User).where(User.mobile == smob))
            if staff_user is None:
                staff_user = User(mobile=smob, name=f"Virtual staff {i}", language=shop.language)
                db.add(staff_user)
            staff_user.mobile_verified_at = staff_user.mobile_verified_at or now
            staff_user.password_hash = hash_password(password)
            db.flush()
            st = db.scalar(select(StaffUser).where(StaffUser.business_id == b.id, StaffUser.wa_id == smob))
            if st is None:
                db.add(StaffUser(business_id=b.id, wa_id=smob, name=f"Counter staff {i}", user_id=staff_user.id))
            else:
                st.active, st.user_id = True, staff_user.id
            out.append({"key": shop.key, "business_id": b.id, "owner": mob[2:], "staff": smob[2:],
                        "lang": shop.language, "gst": shop.gst, "state": shop.state, "segment": shop.segment})
        db.commit()
    return out


def listing() -> list[dict]:
    from app.db import SessionLocal
    from app.models import Business

    with SessionLocal() as db:
        return [{"id": b.id, "name": b.name, "tag": b.signup_tag, "owner": b.owner_wa_id}
                for b in db.scalars(select(Business).where(Business.signup_source == SOURCE).order_by(Business.id))]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["seed", "list"])
    ap.add_argument("--password", default=os.environ.get("VU_PASSWORD", ""))
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for row in listing():
            print(row)
        return 0
    why = refuse_unsafe()
    if why:
        print(why, file=sys.stderr)
        return 2
    if len(a.password) < 10:
        print("give --password (10+ characters) or VU_PASSWORD", file=sys.stderr)
        return 2
    for row in seed(a.password):
        print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

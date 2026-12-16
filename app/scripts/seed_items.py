"""Fill a shop with many items (default 10,000) to see how item search on the bill and purchase forms copes with a
big item list. Names look like a hardware / electrical dealer's, some written short the way owners type them
("Stblzr 4KVA", "Ckt Brkr"), about a third with stock bought at one or two purchase rates.

    python -m app.scripts.seed_items <business_id> [count]

Writes to the database in DATABASE_URL. Only for a test or demo shop: it adds items, price batches and stock
moves, and skips names the shop already has.
"""

from __future__ import annotations

import random
import sys
from datetime import date, timedelta

from sqlalchemy import select

PRODUCTS = [  # (name, unit, HSN, GST %, rough price ₹)
    ("Voltage Stabilizer", "pcs", "8504", 18, 2400), ("Stabiliser", "pcs", "8504", 18, 2200),
    ("Stblzr", "pcs", "8504", 18, 1900), ("Stab", "pcs", "8504", 18, 1800), ("Inverter", "pcs", "8504", 18, 7500),
    ("Inverter Battery", "pcs", "8507", 28, 11000), ("MCB", "pcs", "8536", 18, 180),
    ("Ckt Brkr", "pcs", "8536", 18, 220), ("RCCB", "pcs", "8536", 18, 1400),
    ("Distribution Board", "pcs", "8537", 18, 900), ("DB Box", "pcs", "8537", 18, 650),
    ("Copper Wire", "coil", "8544", 18, 1900), ("FR Wire", "coil", "8544", 18, 1700),
    ("Flexible Cable", "m", "8544", 18, 45), ("Armoured Cable", "m", "8544", 18, 160),
    ("LED Bulb", "pcs", "8539", 12, 90), ("LED Tube Light", "pcs", "8539", 12, 260),
    ("LED Panel", "pcs", "8539", 12, 450), ("Ceiling Fan", "pcs", "8414", 18, 1650),
    ("Exhaust Fan", "pcs", "8414", 18, 950), ("Pedestal Fan", "pcs", "8414", 18, 2100),
    ("Switch", "pcs", "8536", 18, 35), ("Socket", "pcs", "8536", 18, 60), ("Modular Plate", "pcs", "8538", 18, 75),
    ("Ext Brd", "pcs", "8536", 18, 320), ("Extension Board", "pcs", "8536", 18, 380),
    ("PVC Conduit Pipe", "pcs", "3917", 18, 70), ("PVC Pipe", "pcs", "3917", 18, 210),
    ("CPVC Pipe", "pcs", "3917", 18, 330), ("Elbow", "pcs", "3917", 18, 18), ("Tee", "pcs", "3917", 18, 22),
    ("Ball Valve", "pcs", "8481", 18, 260), ("Gate Valve", "pcs", "8481", 18, 540),
    ("Water Tap", "pcs", "8481", 18, 310), ("Wall Putty", "bag", "3214", 18, 780),
    ("Cement", "bag", "2523", 28, 390), ("Primer", "ltr", "3209", 18, 240),
    ("Emulsion Paint", "bucket", "3209", 18, 2900), ("Enamel Paint", "ltr", "3208", 18, 330),
    ("Hammer", "pcs", "8205", 18, 280), ("Screwdriver Set", "set", "8205", 18, 350),
    ("Drill Machine", "pcs", "8467", 18, 2600), ("Drill Bit", "pcs", "8207", 18, 60),
    ("Angle Grinder", "pcs", "8467", 18, 3200), ("Cutting Wheel", "pcs", "6804", 18, 45),
    ("Measuring Tape", "pcs", "9017", 18, 150), ("Spirit Level", "pcs", "9015", 18, 240),
    ("Padlock", "pcs", "8301", 18, 260), ("Door Hinge", "pcs", "8302", 18, 55),
    ("Tower Bolt", "pcs", "8302", 18, 70), ("Nut Bolt", "kg", "7318", 18, 160),
    ("Wood Screw", "box", "7318", 18, 120), ("Anchor Fastener", "box", "7318", 18, 230),
    ("Submersible Pump", "pcs", "8413", 18, 9800), ("Monoblock Pump", "pcs", "8413", 18, 6400),
    ("Water Heater", "pcs", "8516", 18, 5600), ("Geyser", "pcs", "8516", 18, 6200),
    ("Insulation Tape", "pcs", "3919", 18, 20), ("Teflon Tape", "pcs", "3919", 18, 15),
    ("Silicone Sealant", "pcs", "3214", 18, 210), ("Refrigerant Gas R32", "kg", "2903", 18, 520),
]
BRANDS = ["V-Guard", "Microtek", "Luminous", "Havells", "Polycab", "Finolex", "Anchor", "Legrand", "Schneider",
          "Crompton", "Bajaj", "Orient", "Usha", "Philips", "Syska", "Wipro", "Supreme", "Ashirvad", "Astral",
          "Asian Paints", "Berger", "Nerolac", "Bosch", "Stanley", "Taparia", "Godrej", "Kirloskar", "CRI", "Racold",
          "Everest"]
SIZES = {"pcs": ["", "1KVA", "2KVA", "3KVA", "4KVA", "5KVA", "6A", "10A", "16A", "32A", "9W", "12W", "18W", "20W",
                 "1200mm", "900mm", "150mm", "1/2 inch", "3/4 inch", "1 inch", "2P", "4P"],
         "coil": ["1 sqmm", "1.5 sqmm", "2.5 sqmm", "4 sqmm", "6 sqmm"], "m": ["2 core", "3 core", "4 core"],
         "bag": ["20kg", "40kg", "50kg"], "ltr": ["1L", "4L", "500ml"], "bucket": ["10L", "20L"],
         "kg": ["M6", "M8", "M10", "M12", "10kg"], "box": ["25mm", "38mm", "50mm"], "set": ["6 pc", "12 pc"]}
MODELS = ["", "", "", "Pro", "Plus", "Gold", "Digital", "Deluxe", "Neo", "Max", "Mini", "Super"]


def names(count: int, seed: int = 7) -> list[tuple[str, str, str, int, int, str, str]]:
    """count different item names -> (name, unit, hsn, gst %, price ₹, brand, category). Same every run."""
    rnd = random.Random(seed)  # nosec B311 - made-up test data, not security
    out, seen = [], set()
    while len(out) < count:
        prod, unit, hsn, gst, price = rnd.choice(PRODUCTS)
        brand, size, model = rnd.choice(BRANDS), rnd.choice(SIZES.get(unit, [""])), rnd.choice(MODELS)
        parts = [brand, prod, model, size] if rnd.random() < 0.6 else [prod, size, brand, model]
        name = " ".join(p for p in parts if p)
        if len(seen) > count * 0.7 and name.lower() in seen:  # space running out: add a code
            name = f"{name} {rnd.choice('ABCDEFGHJKLMNPRSTUVWXYZ')}{rnd.randint(10, 999)}"
        if name.lower() in seen or len(name) > 80:
            continue
        seen.add(name.lower())
        out.append((name, unit, hsn, gst, int(price * rnd.uniform(0.7, 1.6)), brand, prod.split()[-1]))
    return out


def seed(session, business, count: int = 10000) -> int:
    """Add up to `count` items to the business (with stock for about a third). -> items added."""
    from app.models import Item, StockBatch, StockMove

    have = {n.lower() for n in session.scalars(select(Item.name).where(Item.business_id == business.id))}
    rnd = random.Random(11)  # nosec B311 - made-up test data, not security
    added = 0
    today = date(2026, 12, 1)
    for name, unit, hsn, gst, price, brand, cat in names(count):
        if name.lower() in have:
            continue
        cost = price * 100 * 78 // 100
        it = Item(business_id=business.id, name=name, unit=unit, hsn=hsn, gst_bp=gst * 100, price_paise=price * 100,
                  purchase_paise=cost, cost_paise=cost, brand=brand, category=cat, active=True)
        session.add(it)
        added += 1
        if rnd.random() < 0.35:
            session.flush()
            for k in range(1 if rnd.random() < 0.7 else 2):  # one or two purchase rates in stock
                rate = cost + k * cost // 20
                b = StockBatch(business_id=business.id, item_id=it.id, cost_paise=rate,
                               first_on=today - timedelta(days=30 - k))
                session.add(b)
                session.flush()
                qty = rnd.randint(2, 40)
                session.add(StockMove(business_id=business.id, item_id=it.id, kind="purchase", qty=str(qty),
                                      value_paise=qty * rate, batch_id=b.id, on=b.first_on))
                if rnd.random() < 0.5:
                    session.add(StockMove(business_id=business.id, item_id=it.id, kind="sale",
                                          qty=str(-rnd.randint(1, qty - 1)), batch_id=b.id, on=today))
        if added % 1000 == 0:
            session.flush()
    session.flush()
    return added


def main(argv: list[str]) -> None:
    from app.db import SessionLocal
    from app.models import Business

    if not argv:
        sys.exit(__doc__)
    with SessionLocal() as s:
        b = s.get(Business, int(argv[0]))
        if b is None:
            sys.exit(f"No business {argv[0]}")
        n = seed(s, b, int(argv[1]) if len(argv) > 1 else 10000)
        s.commit()
        print(f"Added {n} items to {b.name}")


if __name__ == "__main__":
    main(sys.argv[1:])

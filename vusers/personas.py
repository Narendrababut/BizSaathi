"""The virtual shopkeepers: who they are, what they stock, who buys from them. Matches app/scripts/virtual_shops.SHOPS
(same keys, same order). All names and numbers are made up; customers have no mobile numbers, so nothing a virtual
user does can send a WhatsApp message to anyone."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Good:
    name: str
    unit: str
    hsn: str
    gst: int  # %
    cost: int  # ₹ per unit before GST, what the supplier charges
    sell: int  # ₹ per unit with GST (what the customer pays) for GST shops, plain price otherwise


@dataclass(frozen=True)
class Persona:
    key: str
    index: int  # 1-based, as in virtual_shops.SHOPS
    lang: str
    gst: bool
    supplier: str
    supplier_gstin: str  # "" = unregistered supplier
    customers: tuple[str, ...]
    goods: tuple[Good, ...]
    expense_cats: tuple[str, ...] = ("rent", "power", "transport")
    bills_a_day: int = 6
    words: dict = field(default_factory=dict)  # things this owner types (notes, wanted items)


PERSONAS = [
    Persona(
        "ta_hardware", 1, "ta", True, "Sri Velan Traders", "33AABCS1429B1ZB",
        ("முருகேசன் கான்ட்ராக்டர்", "Selvi Constructions", "Raja Plumbing Works"),
        (Good("PVC Pipe 1 inch", "pcs", "3917", 18, 160, 210), Good("Cement 50kg", "bag", "2523", 28, 330, 430),
         Good("Wall Putty 40kg", "bag", "3214", 18, 640, 820), Good("Ball Valve 1/2", "pcs", "8481", 18, 190, 260),
         Good("சுத்தியல் Hammer", "pcs", "8205", 18, 210, 290), Good("Binding Wire 1kg", "kg", "7217", 18, 70, 95)),
        words={"note": "கடை வாடகை", "wanted": "Tile Adhesive 20kg"},
    ),
    Persona(
        "hi_kirana", 2, "hi", False, "Agarwal Wholesale", "",
        ("रमेश जी", "Sunita Devi", "Gupta Tea Stall"),
        (Good("Toor Dal 1kg", "kg", "0713", 0, 120, 145), Good("Sugar 1kg", "kg", "1701", 0, 40, 46),
         Good("आटा 10kg", "bag", "1101", 0, 330, 390), Good("Sunflower Oil 1L", "ltr", "1512", 0, 125, 150),
         Good("Tea 250g", "pcs", "0902", 0, 95, 120), Good("Biscuit Pack", "pcs", "1905", 0, 8, 10)),
        expense_cats=("rent", "salary", "power"), bills_a_day=10,
        words={"note": "बिजली बिल", "wanted": "Basmati Rice 5kg"},
    ),
    Persona(
        "en_electrical", 3, "en", True, "Havells Distributor Chennai", "33AAACH0351E1ZC",
        ("Prestige Interiors", "Kumar Electrical Contractor", "Hosur Builders"),
        (Good("MCB 32A SP", "pcs", "8536", 18, 150, 220), Good("FR Wire 1.5 sqmm 90m", "coil", "8544", 18, 1450, 1900),
         Good("LED Bulb 9W", "pcs", "8539", 12, 55, 90), Good("Ceiling Fan 1200mm", "pcs", "8414", 18, 1350, 1850),
         Good("Modular Switch 6A", "pcs", "8536", 18, 22, 35), Good("Stblzr 4KVA", "pcs", "8504", 18, 1900, 2600)),
        words={"note": "Lorry freight", "wanted": "RCCB 40A"},
    ),
    Persona(
        "te_gas", 4, "te", True, "Coolgas India Pvt Ltd", "36AADCC8143K1Z9",
        ("Venkat AC Services", "శ్రీనివాస్ కూలింగ్", "Ravi Fridge Repair"),
        (Good("Gas R32 10kg Cylinder", "pcs", "2903", 18, 4200, 5600), Good("Gas R22 13.6kg Cylinder", "pcs", "2903",
                                                                                18, 5200, 6900),
         Good("Copper Pipe 1/4 15m", "pcs", "7411", 18, 1300, 1750), Good("Capillary Tube", "m", "7411", 18, 30, 45),
         Good("Empty Cylinder 61kg MS R22", "pcs", "7311", 18, 2100, 2800)),
        bills_a_day=5, words={"note": "Tempo hire", "wanted": "Gas R410A 11.3kg"},
    ),
]

BY_KEY = {p.key: p for p in PERSONAS}

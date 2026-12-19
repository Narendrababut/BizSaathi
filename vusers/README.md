# Virtual shopkeepers

Simulated shop owners and counter staff who do a real day's work in BizSaathi and report what broke. Founder,
2026-12-19: "virtual users ... can easily be verifying the application so application can become stronger".

## Who they are

| Shop | Language | GST | What they do |
|---|---|---|---|
| [TEST] Murugan Hardwares, Madurai | Tamil | regular (33) | pipes, cement, putty; contractor customers |
| [TEST] Sharma Kirana Store, Jaipur | Hindi | not registered | dal, sugar, atta; 10 walk-in bills a day |
| [TEST] Lakshmi Electricals, Bengaluru | English | regular (29) | MCBs, wire, fans; supplier in Tamil Nadu (IGST) |
| [TEST] Sri Sai Refrigeration, Hyderabad | Telugu | regular (36) | gas cylinders, copper pipe |

Each shop has an owner login and a staff login (mobiles 99999000xx / 99999001xx, password chosen at seeding).
Customers have no mobile numbers, the "send on WhatsApp" box is always unticked, and seeding refuses a server that
can send WhatsApp messages, so a virtual user can never message anyone.

## What a day covers

Over HTTP, with the same pages and form fields a phone sends (`vusers/day.py`): add items, a purchase bill from the
supplier, 5-10 sales bills (walk-in cash, credit, UPI), PDFs in every size, a payment, a quotation turned into a
bill, an expense, a stock adjustment, a wanted item and an order list, every main screen and Excel download, staff
trying owner-only screens, and edge cases (qty 0 / negative, rate in words, a ₹9,999 crore bill, `<script>` in a
name, a 190-letter Tamil item name, walk-in on credit, the same form sent twice).

Then (`vusers/run.py`): all shops at once, a rush hour (N counters press Make bill at the same moment in one shop),
a phone pass in Chrome at 390 px (`vusers/phone.py`: item search + Make bill by taps, the ← Back trail, ~70 screens
each in the shop's language, JavaScript/CSP errors, pages wider than the phone), and checks (`vusers/checks.py`):
stock moved exactly by what was bought/sold/adjusted, and with `--db` the books balance, bill / invoice / voucher
numbers are unique without gaps, every bill has its voucher.

## Run it

Local (your own copy, any database):

    python -m app.scripts.virtual_shops seed --password 'Some-long-pw1'
    uvicorn app.main:app --port 8000 &
    python -m vusers.run --base http://127.0.0.1:8000 --password 'Some-long-pw1' --db --browser --report report.md

Staging: seed once in the DigitalOcean console of the staging app (`python -m app.scripts.virtual_shops seed
--password ...`), add the same password as the GitHub secret `VU_PASSWORD`, then Actions → "Virtual shopkeepers" runs
every night at 2 am IST (or Run workflow). `--staging` is required for a shared server; any address that isn't local,
staging or listed in `VU_ALLOWED_HOSTS` (for the pilot app) is refused. Never production.

## Google Play

Virtual users are not Google accounts, not Play testers and never installed from Play: they don't count towards the
closed test's 12 testers and must not be used for it. Play's own pre-launch report (Firebase Test Lab robots on real
devices, run automatically on each upload to a testing track) is the complement for the Android app itself.

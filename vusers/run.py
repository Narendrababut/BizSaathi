"""Run the virtual shopkeepers against a BizSaathi server and report what broke.

    python -m vusers.run --base http://127.0.0.1:8000                # local server (seed it first, see README)
    python -m vusers.run --base https://whale-app-3nqe2.ondigitalocean.app --staging   # staging test shops
    options: --shops ta_hardware,hi_kirana  --rush 8  --rush-bills 10  --browser  --report out.md  --db

Never production: the base address must be local, or a known staging / pilot address with --staging. The test shops
must exist (python -m app.scripts.virtual_shops seed). Virtual users are not Google accounts and are not Play testers.
"""

from __future__ import annotations

import argparse
import os
import random
import statistics
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import urlparse

from vusers import checks
from vusers.day import BILL_URL, Shop
from vusers.http import Log, Problem, User
from vusers.personas import BY_KEY, PERSONAS

LOCAL = {"127.0.0.1", "localhost", "testserver"}
STAGING = {"whale-app-3nqe2.ondigitalocean.app"}  # + VU_ALLOWED_HOSTS (comma list) for the pilot app


def allowed(base: str, staging: bool) -> str | None:
    host = urlparse(base).hostname or ""
    if host in LOCAL:
        return None
    extra = {h.strip() for h in os.environ.get("VU_ALLOWED_HOSTS", "").split(",") if h.strip()}
    if host in STAGING | extra:
        return None if staging else f"{host} is a shared server: pass --staging to confirm it's not production"
    return f"refused: {host} is not a local, staging or pilot address (virtual users never run on production)"


@dataclass
class Result:
    started: str
    base: str
    shops: list[str]
    problems: list[Problem] = field(default_factory=list)
    log: Log = field(default_factory=Log)
    rush: dict = field(default_factory=dict)
    browser: list[str] = field(default_factory=list)
    seconds: float = 0
    bills: int = 0


def users_for(base: str, p, password: str, log: Log, n_staff_sessions: int = 1):
    owner = User(base, f"{p.key}/owner", f"99999000{p.index:02d}", password, log)
    staff = User(base, f"{p.key}/staff", f"99999001{p.index:02d}", password, log)
    return owner, staff


def rush_hour(base: str, p, password: str, log: Log, counters: int, bills_each: int) -> dict:
    """`counters` people billing at the same moment in one shop (owner + staff logged in on several phones)."""
    users = []
    for i in range(counters):
        ident = f"99999000{p.index:02d}" if i % 2 == 0 else f"99999001{p.index:02d}"
        users.append(User(base, f"{p.key}/counter{i + 1}", ident, password, log))
    for u in users:
        u.login()
    good = first = p.goods[0]
    made: list[int] = []
    rush_good: list[int] = []
    errors: list[str] = []
    lock = threading.Lock()
    gate = threading.Barrier(counters)

    def counter(u: User, good):
        pages = []
        for _ in range(bills_each):  # each counter has its bill form open, then all press Make bill together
            pages.append(u.get("/app/bills/new").text)
        gate.wait()
        for html in pages:
            u.step = "rush hour: Make bill at the same moment"
            try:
                r = u.submit_html(html, "/app/bills/new", has="contact_id", contact_id="walkin", pay="cash",
                                  send=None, item0=good.name, qty0="1", rate0=str(good.sell), gst0=str(good.gst))
            except Exception as e:  # noqa: BLE001 - written down, the rush goes on
                with lock:
                    errors.append(type(e).__name__)
                continue
            m = BILL_URL.search(str(r.url))
            with lock:
                if m:
                    made.append(int(m.group(1)))
                    if good.name == first.name:
                        rush_good.append(1)
                else:
                    errors.append(f"HTTP {r.status_code}")

    t = time.perf_counter()
    goods = [g for g in p.goods if g.name != good.name]  # one counter sells the rush good, the others other goods
    threads = [threading.Thread(target=counter, args=(u, good if i == 0 else goods[i % len(goods)]))
               for i, u in enumerate(users)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    secs = time.perf_counter() - t
    for u in users:
        u.close()
    tries = counters * bills_each
    if len(made) != tries:
        log.problems.append(Problem(f"{p.key}/rush", "rush hour", f"{tries - len(made)} of {tries} bills failed when "
                                    f"{counters} counters billed at once", detail=", ".join(sorted(set(errors)))[:200]))
    return {"shop": p.key, "counters": counters, "tries": tries, "made": len(made), "seconds": round(secs, 1),
            "bill_ids": made, "good": good.name, "made_rush_good": len(rush_good)}


def browser_pass(base: str, p, password: str) -> list[str]:
    from vusers.phone import day_on_phone

    return day_on_phone(base, p, password)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=os.environ.get("VU_BASE", "http://127.0.0.1:8000"))
    ap.add_argument("--staging", action="store_true")
    ap.add_argument("--password", default=os.environ.get("VU_PASSWORD", ""))
    ap.add_argument("--shops", default=",".join(p.key for p in PERSONAS))
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--rush", type=int, default=6, help="counters billing at once in each shop (0 = no rush hour)")
    ap.add_argument("--rush-bills", type=int, default=5)
    ap.add_argument("--browser", action="store_true", help="also do the day on a phone-sized Chrome")
    ap.add_argument("--db", action="store_true", help="also check the database (local/CI: same DATABASE_URL)")
    ap.add_argument("--report", default="")
    ap.add_argument("--seed", type=int, default=int(time.time()) % 100000)
    a = ap.parse_args(argv)
    why = allowed(a.base, a.staging)
    if why:
        print(why, file=sys.stderr)
        return 2
    if not a.password:
        print("give --password or VU_PASSWORD (the one used with virtual_shops seed)", file=sys.stderr)
        return 2
    run_id = datetime.now(UTC).strftime("%m%d%H%M") + f"{a.seed % 100:02d}"
    res = Result(datetime.now(UTC).isoformat(timespec="seconds"), a.base, a.shops.split(","))
    t0 = time.perf_counter()
    shops, threads = [], []
    for key in res.shops:
        p = BY_KEY[key]
        owner, staff = users_for(a.base, p, a.password, res.log)
        shops.append(Shop(p, owner, staff, run_id, random.Random(a.seed + p.index)))
    # every shop works its day at the same time (several users on the server at once)
    befores: dict[str, dict] = {}

    def work(sh: Shop):
        if not sh.owner.login():
            return
        befores[sh.p.key] = checks.stock_now(sh.owner, [g.name for g in sh.p.goods])
        sh.run(a.rounds)

    for sh in shops:
        threads.append(threading.Thread(target=work, args=(sh,)))
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    for sh in shops:
        if sh.p.key in befores:
            after = checks.stock_now(sh.owner, [g.name for g in sh.p.goods])
            res.log.problems += checks.stock_moved(f"{sh.p.key}/check", befores[sh.p.key], after, sh.book)
        res.bills += len(sh.book.bills)
    if a.rush:
        for sh in shops:
            before = checks.stock_now(sh.owner, [sh.p.goods[0].name])[sh.p.goods[0].name]
            info = rush_hour(a.base, sh.p, a.password, res.log, a.rush, a.rush_bills)
            res.rush[sh.p.key] = info
            res.bills += info["made"]
            after = checks.stock_now(sh.owner, [sh.p.goods[0].name])[sh.p.goods[0].name]
            if before is not None and after is not None and before - after != Decimal(info["made_rush_good"]):
                res.log.problems.append(Problem(f"{sh.p.key}/rush", "rush hour stock",
                                                "stock didn't go down once per bill made at the same time",
                                                detail=f"{info['made']} bills, stock {before} -> {after}"))
    if a.browser:
        for sh in shops:
            try:
                res.browser += browser_pass(a.base, sh.p, a.password)
            except Exception as e:  # noqa: BLE001
                res.browser.append(f"[{sh.p.key}/phone] browser run stopped: {type(e).__name__}: {e}")
    if a.db:
        from sqlalchemy import select

        from app.db import SessionLocal
        from app.models import Business

        with SessionLocal() as db:
            ids = [b.id for b in db.scalars(select(Business).where(Business.signup_source == "virtual_user"))]
        res.log.problems += checks.database(ids)
    for sh in shops:
        sh.owner.close()
        if sh.staff:
            sh.staff.close()
    res.seconds = time.perf_counter() - t0
    res.problems = res.log.problems
    text = report(res)
    print(text)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text)
    return 1 if res.problems or any(b.startswith("[") for b in res.browser) else 0


def report(res: Result) -> str:
    t = res.log.timings
    ms = [x.ms for x in t]
    slow: dict[str, list[float]] = {}
    for x in t:
        slow.setdefault(f"{x.method} {_shape(x.path)}", []).append(x.ms)
    worst = sorted(((statistics.quantiles(v, n=20)[-1] if len(v) >= 2 else v[0], k, len(v))
                    for k, v in slow.items()), reverse=True)[:8]
    lines = [f"# Virtual shopkeepers run {res.started}", "",
             f"Server: {res.base} · shops: {', '.join(res.shops)} · {len(t)} requests · {res.bills} bills · "
             f"{res.seconds:.0f} s", ""]
    if ms:
        q = statistics.quantiles(ms, n=20) if len(ms) >= 2 else [ms[0]] * 19
        lines += [f"Response time: median {statistics.median(ms):.0f} ms, p95 {q[-1]:.0f} ms, max {max(ms):.0f} ms", ""]
    for k, info in res.rush.items():
        lines.append(f"Rush hour {k}: {info['counters']} counters, {info['made']}/{info['tries']} bills made in "
                     f"{info['seconds']} s")
    lines += ["", f"## Problems ({len(res.problems)})", ""]
    lines += [f"- {p.line()}" for p in res.problems] or ["- none"]
    if res.browser:
        lines += ["", "## Phone (Chrome 390 px)", ""] + [f"- {b}" for b in res.browser]
    lines += ["", "## Slowest screens (p95)", ""] + [f"- {k}: {v:.0f} ms ({n} calls)" for v, k, n in worst]
    return "\n".join(lines) + "\n"


def _shape(path: str) -> str:
    import re

    return re.sub(r"/\d+", "/{id}", path)


if __name__ == "__main__":
    raise SystemExit(main())

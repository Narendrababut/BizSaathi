"""The day again on a phone-sized Chrome (390 x 844, touch), with real taps: what the HTTP users can't see. On every
screen it watches for JavaScript errors, blocked scripts (CSP), failed requests, a page wider than the phone, and
error text; it types an item into New bill and picks it from the suggestions, makes the bill, takes a payment, and
walks the Back button."""

from __future__ import annotations

import re
import shutil

from vusers.personas import Persona

W, H = 390, 844


def _chrome() -> str | None:
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


class Phone:
    def __init__(self, base: str, who: str, pw):
        self.base, self.who, self.notes = base.rstrip("/"), who, []
        exe = _chrome()
        self.browser = pw.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else pw.chromium.launch()
        self.ctx = self.browser.new_context(viewport={"width": W, "height": H}, is_mobile=True, has_touch=True,
                                            device_scale_factor=2, service_workers="block", locale="en-IN")
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(8000)
        self.page.on("dialog", lambda d: d.accept())
        self.page.on("console", self._console)
        self.page.on("pageerror", lambda e: self.note("JavaScript error", str(e)[:200]))
        self.page.on("response", self._response)
        self.step = "start"
        self.screens = 0

    def note(self, what: str, detail: str = ""):
        url = self.page.url.replace(self.base, "") if self.page else ""
        line = f"[{self.who}] {self.step}: {what} {url} {detail}".strip()
        if line not in self.notes:
            self.notes.append(line)

    def _console(self, msg):
        if msg.type == "error":
            t = msg.text
            if "Refused to" in t or "Content Security Policy" in t:
                self.note("blocked by the page's security policy (CSP)", t[:200])
            elif "favicon" not in t:
                self.note("console error", t[:200])

    def _response(self, r):
        if r.url.startswith(self.base) and r.status >= 500:
            self.note(f"HTTP {r.status}", r.url.replace(self.base, ""))

    def open(self, path: str):
        self.page.goto(self.base + path, wait_until="load")
        self.screens += 1
        self.look()

    def look(self):
        """What a person sees going wrong on any screen."""
        p = self.page
        # a phone zooms a too-wide page out (innerWidth grows with it), so compare with the phone's own width
        wide = p.evaluate("""(w) => {
          const over = document.documentElement.scrollWidth - w;
          if (over <= 4) return null;
          let worst = null;
          for (const el of document.querySelectorAll('main *')) {
            const r = el.getBoundingClientRect();
            if (r.right > w + 4 && el.children.length === 0 && (el.innerText || '').trim()) {
              worst = (el.innerText || '').trim().slice(0, 40); break; }
          }
          return [over, worst];
        }""", W)
        if wide:
            self.note("screen wider than the phone (scrolls sideways, tabs pushed off)",
                      f"{wide[0]}px too wide at {wide[1]!r}")
        text = p.evaluate("() => document.body ? document.body.innerText : ''")
        for bad in ("Traceback", "Internal Server Error", "undefined", "NaN", "[object Object]", "{{", "None"):
            if re.search(rf"(?<![\w-]){re.escape(bad)}(?![\w-])(?! [a-z])", text):
                self.note("odd text on the screen", repr(bad))

    def tap(self, locator, wait_nav: bool = True):
        if wait_nav:
            with self.page.expect_navigation(wait_until="load"):
                locator.click()
        else:
            locator.click()
        self.page.wait_for_timeout(60)
        self.look()

    def close(self):
        self.ctx.close()
        self.browser.close()


def login(ph: Phone, ident: str, password: str) -> bool:
    ph.step = "log in"
    ph.open("/login")
    ph.page.fill("input[name=ident]", ident)
    ph.page.fill("input[name=password]", password)
    ph.tap(ph.page.locator("form[action='/login'] button").first)
    if "/app" not in ph.page.url:
        ph.note("could not log in")
        return False
    return True


def new_bill(ph: Phone, p: Persona) -> bool:
    page = ph.page
    ph.step = "New bill: walk-in, type an item, pick it"
    ph.open("/app/bills/new")
    walkin = page.locator("[data-walkin]")
    if walkin.count():
        walkin.first.click()
    g = p.goods[0]
    box = page.locator("input[name=item0]")
    box.click()
    box.type(g.name[:5], delay=40)
    try:
        page.wait_for_selector("#isugg li", timeout=4000)
    except Exception:  # noqa: BLE001
        ph.note("no item suggestions after typing", g.name[:5])
        box.fill(g.name)
    else:
        opt = page.locator("#isugg li", has_text=g.name)
        if opt.count():
            opt.first.click()
        else:
            ph.note("typed item not among the suggestions", g.name)
            box.fill(g.name)
    page.fill("input[name=qty0]", "2")
    rate = page.locator("input[name=rate0]")
    if not rate.input_value():
        ph.note("price not filled in after picking the item", g.name)
        rate.fill(str(g.sell))
    page.wait_for_timeout(150)
    total = page.locator("[data-savetotal]").inner_text() if page.locator("[data-savetotal]").count() else ""
    if not re.search(r"\d", total):
        ph.note("save bar shows no total before Make bill", total)
    send = page.locator("input[name=send]")
    if send.count() and send.is_checked():
        send.uncheck()
    ph.step = "Make bill"
    btn = page.locator(".savebar-btn")
    if not btn.is_visible():
        ph.note("Make bill button not on screen")
    ph.tap(btn.first)
    if not re.search(r"/app/bills/\d+", page.url):
        ph.note("bill not made from the phone", page.url)
        return False
    return True


def back_walk(ph: Phone):
    """Home -> Menu -> Stock -> an item; the header ← must come back the same way."""
    page = ph.page
    ph.step = "Back button"
    ph.open("/app")
    trail = ["/app"]
    for sel in ("nav.tabs a[href='/app/more']", "main a[href='/app/stock']", "main a[href^='/app/stock/']"):
        loc = page.locator(sel)
        if not loc.count():
            ph.note("link not found", sel)
            return
        ph.tap(loc.first)
        trail.append(page.url.replace(ph.base, "").split("?")[0])
    for want in reversed(trail[:-1]):
        back = page.locator("header.top a[data-back], header a[data-back]")
        if not back.count():
            ph.note("no ← Back on this screen")
            return
        ph.tap(back.first)
        got = page.url.replace(ph.base, "").split("?")[0]
        if got != want:
            ph.note("← Back went to the wrong screen", f"expected {want}, got {got}")
            return


def screens(ph: Phone, owner: bool):
    """Every screen the Menu and Home link to, and one level below each (in the shop's own language)."""
    ph.step = "every screen from the Menu"
    seen: set[str] = set()
    todo = ["/app", "/app/more"]
    skip = re.compile(r"\.(pdf|xlsx|bin|png|csv|json)$|/logout|/delete|/cancel|/undo|/remove|^/app/voice|/photo/")
    while todo and len(seen) < 70:
        path = todo.pop(0)
        if path in seen or skip.search(path.split("?")[0]):
            continue
        seen.add(path)
        ph.step = f"screen {path}"
        try:
            ph.open(path)
        except Exception as e:  # noqa: BLE001
            ph.note("screen did not open", f"{type(e).__name__}: {str(e).splitlines()[0][:120]}")
            continue
        if len(seen) <= 25:  # links of the first screens: Home, Menu and what they open
            hrefs = ph.page.eval_on_selector_all("main a[href^='/app']", "els => els.map(e => e.getAttribute('href'))")
            for href in hrefs:
                href = href.split("#")[0]
                if href and href not in seen and href not in todo:
                    todo.append(href)


def day_on_phone(base: str, p: Persona, password: str) -> list[str]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        ph = Phone(base, f"{p.key}/phone", pw)
        try:
            if login(ph, f"99999000{p.index:02d}", password):
                for step in (new_bill, back_walk, screens):
                    try:
                        step(ph, p) if step is new_bill else step(ph) if step is back_walk else step(ph, True)
                    except Exception as e:  # noqa: BLE001 - one stuck step doesn't end the phone day
                        ph.note("step stopped", f"{type(e).__name__}: {str(e).splitlines()[0][:160]}")
        finally:
            ph.close()
    ph.notes.append(f"({p.key}/phone: {ph.screens} screens opened)")
    return ph.notes

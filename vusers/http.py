"""A virtual user over plain HTTP (same requests a phone's browser sends: cookies, CSRF from the page, form fields
taken from the page). Every response is checked; problems are collected, not raised, so one bug doesn't stop the day."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx

from vusers import forms

SERVER_ERROR = re.compile(r"Traceback \(most recent call last\)|Internal Server Error|jinja2\.exceptions")


@dataclass
class Problem:
    who: str
    step: str
    what: str
    url: str = ""
    detail: str = ""

    def line(self) -> str:
        return f"[{self.who}] {self.step}: {self.what} {self.url} {self.detail}".strip()


@dataclass
class Timing:
    method: str
    path: str
    ms: float
    status: int


@dataclass
class Log:
    problems: list[Problem] = field(default_factory=list)
    timings: list[Timing] = field(default_factory=list)
    steps: int = 0


class User:
    PHONE_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0 Mobile Safari/537.36 BizSaathi-virtual-user")

    def __init__(self, base: str, who: str, ident: str, password: str, log: Log, client: httpx.Client | None = None):
        """client: an httpx.Client to use instead of a new one (tests pass FastAPI's TestClient)."""
        self.base, self.who, self.ident, self.password, self.log = base.rstrip("/"), who, ident, password, log
        self.own = client is None
        self.c = client or httpx.Client(base_url=self.base, follow_redirects=True, timeout=60)
        self.c.headers.update({"user-agent": self.PHONE_UA, "accept": "text/html,application/xhtml+xml"})
        self.step = "start"
        self.last: httpx.Response | None = None

    # ---- plumbing ----
    def problem(self, what: str, detail: str = "", url: str = ""):
        self.log.problems.append(Problem(self.who, self.step, what, url or (str(self.last.url) if self.last else ""),
                                         detail[:300]))

    def _req(self, method: str, path: str, ok=(200,), **kw) -> httpx.Response:
        t = time.perf_counter()
        try:
            r = self.c.request(method, path, **kw)
        except httpx.HTTPError as e:
            self.log.timings.append(Timing(method, path, (time.perf_counter() - t) * 1000, 0))
            self.problem("request failed", f"{type(e).__name__}: {e}", url=path)
            raise
        ms = (time.perf_counter() - t) * 1000
        self.log.timings.append(Timing(method, path.split("?")[0], ms, r.status_code))
        self.last = r
        if r.status_code >= 500:
            self.problem(f"HTTP {r.status_code}", r.text[:300], url=path)
        elif r.status_code not in ok:
            self.problem(f"HTTP {r.status_code}", r.text[:200], url=path)
        ctype = r.headers.get("content-type", "")
        if "text/html" in ctype and SERVER_ERROR.search(r.text):
            self.problem("error text on the page", SERVER_ERROR.search(r.text).group(0), url=path)
        return r

    def get(self, path: str, **kw) -> httpx.Response:
        return self._req("GET", path, **kw)

    def post(self, path: str, data, **kw) -> httpx.Response:
        if isinstance(data, list):  # repeated names (ids=1&ids=2) as a browser sends them
            return self._req("POST", path, content=urlencode(data).encode(),
                             headers={"content-type": "application/x-www-form-urlencoded"}, **kw)
        return self._req("POST", path, data=data, **kw)

    def submit(self, page_path: str, action: str | None = None, has: str | None = None, **typed) -> httpx.Response:
        """Open a page, fill its form like a person (typed fields), send it."""
        page = self.get(page_path)
        return self.submit_html(page.text, action, has, **typed)

    def submit_html(self, html: str, action: str | None = None, has: str | None = None, **typed) -> httpx.Response:
        f = forms.find(html, action, has)
        return self.post(f.action or str(self.last.url), data=f.values(**typed))

    # ---- day ----
    def login(self) -> bool:
        self.step = "login"
        page = self.get("/login")
        r = self.submit_html(page.text, "/login", ident=self.ident, password=self.password)
        if "/app" not in str(r.url):
            self.problem("could not log in", re.sub(r"\s+", " ", r.text[-300:]))
            return False
        return True

    def close(self):
        if self.own:
            self.c.close()


def flash_of(html: str) -> str:
    """Words of the page's done/refused message (toast or red box)."""
    m = re.search(r'data-toast[^>]*>(.*?)</', html, re.S) or re.search(r'role="alert"[^>]*>(.*?)</div>', html, re.S)
    return re.sub(r"<[^>]+>|\s+", " ", m.group(1)).strip() if m else ""


def refused(html: str) -> str:
    m = re.search(r'role="alert"[^>]*>(.*?)</div>', html, re.S)
    return re.sub(r"<[^>]+>|\s+", " ", m.group(1)).strip() if m else ""

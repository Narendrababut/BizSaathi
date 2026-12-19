"""Fill and send a page's HTML form the way a browser would: every field with its current value, then the fields the
virtual user types. Keeps the HTTP-level users honest (no hand-made POST bodies that a real phone could never send)."""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser


@dataclass
class Form:
    action: str
    method: str
    fields: list[tuple[str, str]] = field(default_factory=list)
    names: set[str] = field(default_factory=set)  # every field name the form has (also unticked boxes)
    attrs: dict = field(default_factory=dict)
    buttons: list[tuple[str, str]] = field(default_factory=list)  # submit buttons with a name: (name, value)

    def values(self, **typed: str) -> list[tuple[str, str]]:
        """Fields as sent, with `typed` replacing (or adding) values. A value None drops the field (box unticked)."""
        out = [(k, v) for k, v in self.fields if k not in typed]
        out += [(k, v) for k, v in typed.items() if v is not None]
        return out


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms: list[Form] = []
        self.cur: Form | None = None
        self.select: tuple[str, list[tuple[str, bool]]] | None = None
        self.textarea: str | None = None
        self.text = ""
        self.loose: list[tuple[str, dict]] = []  # inputs with form="id" outside their form

    def handle_starttag(self, tag, attrs):
        a = {k: (v if v is not None else "") for k, v in attrs}
        if tag == "form":
            self.cur = Form(a.get("action", ""), (a.get("method") or "get").lower(), attrs=a)
            self.forms.append(self.cur)
            return
        if tag in ("input", "select", "textarea", "button") and a.get("form") and (
                self.cur is None or a["form"] != self.cur.attrs.get("id")):
            self.loose.append((tag, a))
            return
        if self.cur is None:
            return
        name = a.get("name")
        if tag == "button" and name and (a.get("type") or "submit") == "submit":
            self.cur.buttons.append((name, a.get("value", "")))
            return
        if tag == "input" and name:
            self.cur.names.add(name)
            t = (a.get("type") or "text").lower()
            if t in ("submit", "button", "image", "reset", "file"):
                return
            if t in ("checkbox", "radio") and "checked" not in a:
                return
            if "disabled" in a:
                return
            self.cur.fields.append((name, a.get("value", "on" if t in ("checkbox", "radio") else "")))
        elif tag == "select" and name:
            self.cur.names.add(name)
            self.select = (name, [])
        elif tag == "option" and self.select is not None:
            self.select[1].append((a.get("value", ""), "selected" in a))
        elif tag == "textarea" and name:
            self.cur.names.add(name)
            self.textarea, self.text = name, ""

    def handle_data(self, data):
        if self.textarea is not None:
            self.text += data

    def handle_endtag(self, tag):
        if tag == "form":
            self.cur = None
        elif tag == "select" and self.select is not None and self.cur is not None:
            name, opts = self.select
            if opts:
                chosen = next((v for v, s in opts if s), opts[0][0])
                self.cur.fields.append((name, chosen))
            self.select = None
        elif tag == "textarea" and self.textarea is not None and self.cur is not None:
            self.cur.fields.append((self.textarea, self.text))
            self.textarea = None


def forms(html: str) -> list[Form]:
    p = _Parser()
    p.feed(html)
    return p.forms


def find(html: str, action: str | None = None, has: str | None = None, method: str = "post") -> Form:
    """The form whose action starts with `action` (and that has a field named `has`)."""
    for f in forms(html):
        if f.method != method:
            continue
        if action is not None and not f.action.split("?")[0] == action and not f.action.startswith(action):
            continue
        if has is not None and has not in f.names:
            continue
        return f
    raise LookupError(f"no {method} form action={action!r} has={has!r}")

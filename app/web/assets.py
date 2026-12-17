"""Version of the browser files (app.css, app.js, sw.js, offline.html), from their contents.

Pages link `/static/web/app.css?v=<VERSION>` and the service worker's cache is named after it, so a phone
never keeps showing an old app.css or app.js after a deploy (the service worker serves static files from
its cache first; a new name = a new file and a new cache)."""

import hashlib
from pathlib import Path

STATIC = Path(__file__).parent / "static"
FILES = ("app.css", "app.js", "sw.js", "offline.html")


def _version() -> str:
    h = hashlib.sha256()
    for name in FILES:
        h.update((STATIC / name).read_bytes())
    return h.hexdigest()[:10]


VERSION = _version()


def sw_text() -> str:
    """sw.js with the cache name and the cached file links carrying VERSION."""
    text = (STATIC / "sw.js").read_text(encoding="utf-8")
    return text.replace("__ASSET_V__", VERSION)

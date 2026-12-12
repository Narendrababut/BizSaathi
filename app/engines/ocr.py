"""Free text reading of bill photos on our own server (RapidOCR = PaddleOCR models on ONNX Runtime, Apache 2.0).

OCR only turns the photo into words with positions. `layout()` straightens the tilt and rebuilds the rows and
columns so `doc_reader` can pick out the bill lines, exactly as it does for a text PDF. No AI, no cost per photo.
One photo at a time (~400 MB while reading; the server also makes posters and videos)."""
from __future__ import annotations

import logging
import math
import statistics
import threading

from app.config import get_settings

log = logging.getLogger(__name__)

MIN_CONF = 0.5  # words the OCR itself is unsure of are dropped
WAIT_SECS = 20  # another photo is being read: wait this long, then leave it to the AI

_engine = None
_lock = threading.Lock()
_broken = False


def available() -> bool:
    if _broken or not get_settings().ocr_enabled:
        return False
    try:
        import rapidocr  # noqa: F401
    except ImportError:
        return False
    return True


def _get_engine():
    global _engine
    if _engine is None:
        from rapidocr import RapidOCR

        _engine = RapidOCR(params={"Global.log_level": "warning"})
    return _engine


def words(image: bytes) -> list[dict]:
    """[{poly: 4 corner points, text, conf}] or [] when OCR is off, busy or fails."""
    global _broken
    if not available() or not _lock.acquire(timeout=WAIT_SECS):
        return []
    try:
        result = _get_engine()(image)
        if result is None or result.boxes is None:
            return []
        return [{"poly": [[float(x), float(y)] for x, y in box], "text": str(text), "conf": float(conf)}
                for box, text, conf in zip(result.boxes, result.txts, result.scores, strict=False)]
    except Exception:  # noqa: BLE001 - OCR must never break bill reading: the AI is still there
        log.exception("ocr failed")
        _broken = _engine is None  # the engine could not even start: stop trying until restart
        return []
    finally:
        _lock.release()


def layout(boxes: list[dict]) -> str:
    """OCR words -> plain text that keeps the bill's columns: undo the tilt, group into rows, place words by x."""
    boxes = [b for b in boxes if b["conf"] >= MIN_CONF and b["text"].strip()]
    if not boxes:
        return ""
    angles = [math.atan2(b["poly"][1][1] - b["poly"][0][1], b["poly"][1][0] - b["poly"][0][0])
              for b in boxes if b["poly"][1][0] - b["poly"][0][0] > 40]
    a = -statistics.median(angles) if angles else 0.0
    cos, sin = math.cos(a), math.sin(a)
    rows = []
    for b in boxes:
        xs = [x * cos - y * sin for x, y in b["poly"]]
        ys = [x * sin + y * cos for x, y in b["poly"]]
        rows.append((sum(ys) / len(ys), min(xs), max(ys) - min(ys), max(xs) - min(xs), b["text"].strip()))
    height = statistics.median(r[2] for r in rows) or 1
    char_w = statistics.median(r[3] / len(r[4]) for r in rows) or 1
    rows.sort()
    lines, cur = [], []
    for r in rows:
        if cur and r[0] - cur[-1][0] > height * 0.6:
            lines.append(cur)
            cur = []
        cur.append(r)
    lines.append(cur)
    left = min(r[1] for r in rows)
    out = []
    for line in lines:
        s = ""
        for r in sorted(line, key=lambda r: r[1]):
            col = int((r[1] - left) / char_w)
            s += " " * max(1 if s else 0, col - len(s)) + r[4]
        out.append(s)
    return "\n".join(out)


def read_text(image: bytes) -> str:
    return layout(words(image))

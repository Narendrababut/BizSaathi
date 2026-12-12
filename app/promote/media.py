"""Posters and short videos for offers, made from templates (Pillow + bundled Noto fonts, OFL licence).
No AI image/video generation: cheap enough for a ₹100–200 plan. Text shaping for Hindi/Tamil/Telugu uses raqm."""

import io
import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.i18n import detect_script

log = logging.getLogger(__name__)
FONTS = Path(__file__).parent / "fonts"
FONT_FOR = {"hi": "NotoSansDevanagari.ttf", "ta": "NotoSansTamil.ttf", "te": "NotoSansTelugu.ttf", None: "NotoSans.ttf"}
GREEN, DARK, CREAM, GOLD = (11, 122, 75), (8, 60, 38), (255, 250, 240), (255, 196, 61)
MAX_PHOTO_BYTES = 5 * 1024 * 1024


def _font(text: str, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONTS / FONT_FOR.get(detect_script(text), "NotoSans.ttf")), size)
    try:
        f.set_variation_by_axes([weight or (800 if size >= 60 else 500), 100])  # axes: weight, width
    except (OSError, ValueError):
        pass
    return f


def _wrap(draw: ImageDraw.ImageDraw, text: str, size: int, width: int, max_lines: int) -> tuple[list[str], int]:
    """Wrap words to fit; shrink the font until it fits in max_lines."""
    while True:
        font = _font(text, size)
        lines, line = [], ""
        for word in text.split():
            trial = f"{line} {word}".strip()
            if draw.textlength(trial, font=font) <= width:
                line = trial
            else:
                if line:
                    lines.append(line)
                line = word
        if line:
            lines.append(line)
        if len(lines) <= max_lines or size <= 26:
            return lines[:max_lines], size
        size -= 4


def clean_photo(data: bytes, max_bytes: int = MAX_PHOTO_BYTES, side: int = 1600) -> bytes | None:
    """Re-encode an uploaded photo (drops EXIF/location data, limits size). None if it isn't a usable image."""
    if not data or len(data) > max_bytes:
        return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in ("JPEG", "PNG", "WEBP"):
                return None
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((side, side))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=85)
            return out.getvalue()
    except (OSError, Image.DecompressionBombError, ValueError):
        return None


def poster(shop: str, title: str, text: str, footer: str, size: tuple[int, int], photo: bytes | None = None) -> bytes:
    """Square (1080x1080) or story (1080x1920) PNG."""
    w, h = size
    im = Image.new("RGB", size, CREAM)
    d = ImageDraw.Draw(im)
    top = 0
    if photo:
        with Image.open(io.BytesIO(photo)) as ph:
            ph_h = int(h * (0.45 if h > w else 0.42))
            im.paste(ImageOps.fit(ph.convert("RGB"), (w, ph_h)), (0, 0))
            top = ph_h
    else:
        d.rectangle([0, 0, w, 40], fill=GOLD)
        top = 40
    pad, fh = 70, 150
    d.rectangle([0, top, w, top + 110], fill=GREEN)  # shop name band
    d.text((pad, top + 55), shop[:40], font=_font(shop, 50, 700), fill="white", anchor="lm")
    area_top, area_bottom = top + 110, h - fh
    title_lines, fs = _wrap(d, title, 104 if h > w else 92, w - 2 * pad, 3)
    body_lines, bs = _wrap(d, text, 50 if h > w else 46, w - 2 * pad, 9 if h > w else 5)
    block = len(title_lines) * int(fs * 1.3) + 40 + len(body_lines) * int(bs * 1.45)
    y = area_top + max(40, (area_bottom - area_top - block) // 2)
    d.rectangle([pad, y - 28, pad + 120, y - 18], fill=GOLD)  # accent bar
    for line in title_lines:
        d.text((pad, y), line, font=_font(line, fs), fill=DARK)
        y += int(fs * 1.3)
    y += 40
    for line in body_lines:
        d.text((pad, y), line, font=_font(line, bs), fill=(45, 45, 45))
        y += int(bs * 1.45)
    # footer: how to enquire
    d.rectangle([0, h - fh, w, h], fill=DARK)
    d.text((w // 2, h - fh // 2), footer, font=_font(footer, 46, 700), fill=GOLD, anchor="mm")
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return out.getvalue()


def video(story_png: bytes, seconds: int = 8, fps: int = 20) -> bytes | None:
    """Short MP4 (720x1280, slow zoom on the story poster) for WhatsApp Status / Reels / Shorts. Silent: add
    licence-free music later. None if ffmpeg isn't available."""
    try:
        import tempfile

        import imageio_ffmpeg
    except ImportError:
        return None
    base = Image.open(io.BytesIO(story_png)).convert("RGB").resize((720, 1280))
    frames = seconds * fps
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "offer.mp4"
        try:
            writer = imageio_ffmpeg.write_frames(str(path), (720, 1280), fps=fps, codec="libx264", quality=6,
                                                 pix_fmt_out="yuv420p", macro_block_size=8,
                                                 output_params=["-movflags", "+faststart"])
            writer.send(None)
            for i in range(frames):
                zoom = 1 + 0.08 * i / frames
                cw, ch = int(720 / zoom), int(1280 / zoom)
                x, y = (720 - cw) // 2, (1280 - ch) // 2
                writer.send(base.crop((x, y, x + cw, y + ch)).resize((720, 1280)).tobytes())
            writer.close()
            return path.read_bytes()
        except Exception:  # noqa: BLE001 - a failed video must not lose the posters
            log.exception("video encoding failed")
            return None

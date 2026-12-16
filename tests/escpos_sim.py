"""A simulated ESC/POS thermal printer for tests: reads the bytes a real 58/80 mm printer would get, refuses any
command it doesn't know (a real printer would print it as junk), checks text lines and pictures fit the paper, and
keeps what was printed: text lines (with bold/big/alignment) and pictures. paper() draws the roll as an image."""

from dataclasses import dataclass, field

from PIL import Image, ImageDraw


@dataclass
class Printed:
    kind: str  # text | image
    text: str = ""
    bold: bool = False
    big: bool = False
    align: int = 0
    image: Image.Image | None = None


@dataclass
class Printer:
    cols: int  # characters per line in font A (12x24)
    dots: int  # dots per line
    out: list[Printed] = field(default_factory=list)
    cut: bool = False
    feeds: int = 0
    resets: int = 0

    @classmethod
    def mm(cls, width: int) -> "Printer":
        return cls(cols={58: 32, 80: 48}[width], dots={58: 384, 80: 576}[width])

    def feed(self, data: bytes) -> "Printer":
        i, line = 0, bytearray()
        bold = big = False
        align = 0

        def flush():
            text = line.decode("ascii")
            limit = self.cols // (2 if big else 1)
            assert len(text) <= limit, f"line wider than the paper ({len(text)} > {limit}): {text!r}"
            self.out.append(Printed("text", text, bold, big, align))
            line.clear()

        while i < len(data):
            b = data[i]
            if b == 0x0A:
                flush()
                i += 1
            elif b == 0x1B:
                cmd = data[i + 1]
                if cmd == ord("@"):
                    self.resets += 1
                    bold = big = False
                    align = 0
                    i += 2
                elif cmd == ord("t"):
                    assert data[i + 2] == 0, "code page must be 437"
                    i += 3
                elif cmd == ord("a"):
                    align = data[i + 2]
                    assert align in (0, 1, 2)
                    i += 3
                elif cmd == ord("E"):
                    bold = bool(data[i + 2])
                    i += 3
                elif cmd == ord("d"):
                    self.feeds += data[i + 2]
                    i += 3
                else:
                    raise AssertionError(f"unknown ESC command {cmd:#x} at {i}")
            elif b == 0x1D:
                cmd = data[i + 1]
                if cmd == ord("!"):
                    n = data[i + 2]
                    assert n in (0, 0x11)
                    big = n == 0x11
                    i += 3
                elif cmd == ord("V"):
                    assert data[i + 2] in (0x41, 0x42)
                    self.cut = True
                    i += 4
                elif cmd == ord("v") and data[i + 2] == ord("0"):
                    assert data[i + 3] == 0, "normal-size raster only"
                    wb = data[i + 4] | data[i + 5] << 8
                    h = data[i + 6] | data[i + 7] << 8
                    assert wb * 8 == self.dots, f"picture {wb * 8} dots wide, paper is {self.dots}"
                    assert 0 < h <= 255
                    body = data[i + 8:i + 8 + wb * h]
                    assert len(body) == wb * h, "picture cut short"
                    img = Image.new("1", (wb * 8, h), 1)
                    px = img.load()
                    for y in range(h):
                        for xb in range(wb):
                            byte = body[y * wb + xb]
                            for bit in range(8):
                                if byte & (0x80 >> bit):
                                    px[xb * 8 + bit, y] = 0
                    self._picture(img)
                    i += 8 + wb * h
                else:
                    raise AssertionError(f"unknown GS command {cmd:#x} at {i}")
            elif 32 <= b < 127:
                line.append(b)
                i += 1
            else:
                raise AssertionError(f"byte {b:#x} at {i} is not printable ASCII or a known command")
        assert not line, "text left without a line feed"
        return self

    def _picture(self, img):
        last = self.out[-1] if self.out else None
        if last and last.kind == "image" and last.image.width == img.width and getattr(last, "_open", False):
            joined = Image.new("1", (img.width, last.image.height + img.height), 1)
            joined.paste(last.image, (0, 0))
            joined.paste(img, (0, last.image.height))
            last.image = joined
        else:
            p = Printed("image", image=img)
            p._open = True
            self.out.append(p)

    @property
    def texts(self) -> list[str]:
        return [p.text for p in self.out if p.kind == "text"]

    @property
    def images(self) -> list[Image.Image]:
        return [p.image for p in self.out if p.kind == "image"]

    def has(self, words: str) -> bool:
        return any(words in t for t in self.texts)

    def paper(self) -> Image.Image:
        """What came out of the printer, roughly (text in a plain bitmap font)."""
        h = 0
        for p in self.out:
            h += p.image.height if p.kind == "image" else 24 * (2 if p.big else 1)
        img = Image.new("L", (self.dots, h + 24), 255)
        d = ImageDraw.Draw(img)
        y = 0
        for p in self.out:
            if p.kind == "image":
                img.paste(p.image.convert("L"), (0, y))
                y += p.image.height
                continue
            cw = self.dots / self.cols * (2 if p.big else 1)
            x = {0: 0, 1: (self.dots - len(p.text) * cw) / 2, 2: self.dots - len(p.text) * cw}[p.align]
            for n, ch in enumerate(p.text):
                d.text((x + n * cw, y + 4), ch, fill=0)
                if p.bold:
                    d.text((x + n * cw + 1, y + 4), ch, fill=0)
            y += 24 * (2 if p.big else 1)
        return img

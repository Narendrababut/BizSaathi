"""Local WhatsApp simulator: run a shop's credit book end to end with no Meta account.

    python -m app.scripts.chat            (uses simulator.db; delete it to start fresh)

Type messages as the shop owner. Commands:
  /as <number>         switch sender (e.g. a customer's number, 9876543210)
  /b <id>              tap a button or list row by its id (shown in [brackets])
  /card <name> <phone> share a contact card
  /voice <words>       send a voice note that "says" these words (simulated speech-to-text)
  /tick [+2h|+1d]      move the clock forward (optional) and run the scheduler
  /quit

Free text, support questions and AI understanding need AI_ENABLED=true in .env and Claude credentials
(`ant auth login` or ANTHROPIC_API_KEY). Without them, typed commands still work.
"""

import os
import re
import sys
from datetime import timedelta
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "sqlite:///./simulator.db")
os.environ["WA_ACCESS_TOKEN"] = ""  # nosec B105 - never send for real from the simulator

from app.bot import templates as T  # noqa: E402
from app.bot.router import handle_inbound, record_inbound  # noqa: E402
from app.bot.tick import run_tick  # noqa: E402
from app.dates import fmt_when  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.engines.credit import normalize_phone  # noqa: E402
from app.models import utcnow  # noqa: E402

OUT = Path("sim_out")


class PrintSender:
    def __init__(self):
        self.media: dict[str, tuple[str, bytes]] = {}

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        return media_id.removeprefix("sim:").encode(), "audio/ogg"

    def upload_media(self, data: bytes, filename: str, mime: str) -> str:
        mid = f"m{len(self.media) + 1}"
        self.media[mid] = (filename, data)
        return mid

    def send(self, to: str, m: dict) -> dict:
        print(f"\n  ── to +{to} ──")
        kind = m["type"]
        if kind == "text":
            print(_indent(m["text"]["body"]))
        elif kind == "interactive":
            i = m["interactive"]
            print(_indent(i["body"]["text"]))
            if i["type"] == "button":
                for b in i["action"]["buttons"]:
                    print(f"    [{b['reply']['id']}] {b['reply']['title']}")
            else:
                for r in i["action"]["sections"][0]["rows"]:
                    print(f"    [{r['id']}] {r['title']}")
        elif kind == "document":
            print(_indent(m["document"]["caption"]))
            print(f"    📎 {self._save(m['document']['id'])}")
        elif kind == "template":
            t = m["template"]
            body = next(c for c in t["components"] if c["type"] == "body")
            print(_indent(f"(template {t['name']}, {t['language']['code']}) " + T.TEMPLATES[t["name"]].render(
                [p["text"] for p in body["parameters"]], t["language"]["code"])))
            for c in t["components"]:
                if c["type"] == "header":
                    print(f"    📎 {self._save(c['parameters'][0]['document']['id'])}")
                elif c.get("sub_type") == "url":
                    print(f"    [Pay now] -> http://localhost:8000/pay/{c['parameters'][0]['text']}")
                elif c.get("sub_type") == "quick_reply":
                    print(f"    [{c['parameters'][0]['payload']}]")
        return {"messages": [{"id": f"sim-{os.urandom(4).hex()}"}]}

    def _save(self, media_id: str) -> str:
        name, data = self.media[media_id]
        OUT.mkdir(exist_ok=True)
        path = OUT / name
        path.write_bytes(data)
        return str(path.resolve())


class SimSTT:
    """Pretends to transcribe: the simulated voice note's bytes are the words themselves."""

    def transcribe(self, audio: bytes, mime: str) -> tuple[str, str | None]:
        return audio.decode(), None


def _indent(s: str) -> str:
    return "\n".join("    " + line for line in s.splitlines())


def main() -> None:
    init_db()
    sender = PrintSender()
    me = owner = "919000000001"
    offset = timedelta()
    n = 0
    print(__doc__)
    print(f"You are +{owner} (shop owner). Say hi to start.\n")
    while True:
        try:
            line = input(f"+{me} › ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        now = utcnow() + offset
        if line == "/quit":
            break
        if line.startswith("/as"):
            parts = line.split()
            me = (normalize_phone(parts[1]) or parts[1]) if len(parts) > 1 else owner
            print(f"  now sending as +{me}")
            continue
        if line.startswith("/tick"):
            if m := re.search(r"\+(\d+)([hdm])", line):
                unit = {"h": "hours", "d": "days", "m": "minutes"}[m.group(2)]
                offset += timedelta(**{unit: int(m.group(1))})
                now = utcnow() + offset
            with SessionLocal() as s:
                print(f"  clock: {fmt_when(now)} IST -> {run_tick(s, sender, now)}")
            continue
        n += 1
        msg: dict = {"id": f"sim-in-{os.getpid()}-{n}", "from": me}
        if line.startswith("/b "):
            rid = line[3:].strip()
            msg |= {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": {
                "id": rid, "title": rid}}}
            if rid.split(":")[0] in ("paid", "later"):
                msg = {"id": msg["id"], "from": me, "type": "button", "button": {"payload": rid, "text": rid}}
        elif line.startswith("/voice "):
            msg |= {"type": "audio", "audio": {"id": "sim:" + line[7:].strip(), "voice": True}}
        elif line.startswith("/card "):
            parts = line[6:].rsplit(" ", 1)
            msg |= {"type": "contacts", "contacts": [{"name": {"formatted_name": parts[0]},
                                                      "phones": [{"phone": parts[-1]}]}]}
        else:
            msg |= {"type": "text", "text": {"body": line}}
        with SessionLocal() as s:
            if record_inbound(s, msg):
                handle_inbound(s, sender, msg, now, stt=SimSTT())
        print()


if __name__ == "__main__":
    sys.exit(main())

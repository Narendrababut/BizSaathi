"""Live check of the AI interpreter and support agent against the real Claude API (costs a few paise).

    ant auth login        # or set ANTHROPIC_API_KEY
    python -m app.scripts.ai_smoke
"""

import json

from app.ai.claude import ClaudeAI
from app.ai.intent import to_cmd
from app.models import utcnow

SAMPLES = [
    ("hi", "aaj ramesh bhai ne dhai sau ka atta udhaar liya"),
    ("hi", "सुरेश ने कल 300 रुपये जमा किए"),
    ("ta", "ரமேஷ் அடுத்த திங்கள் பணம் தருவதாகச் சொன்னார்"),
    ("te", "రమేష్‌కు రేపు ఉదయం 10 గంటలకు రిమైండర్ పంపు"),
    ("en", "why didn't my reminder go to Ramesh?"),
    ("en", "thanks a lot!"),
]


def main() -> None:
    ai = ClaudeAI()
    now = utcnow()
    for lang, text in SAMPLES:
        intent = ai.interpret(text, lang, ["Ramesh", "Suresh Kumar"])
        cmd = to_cmd(intent, now) if intent["intent"] == "command" else None
        print(f"\n> [{lang}] {text}\n  intent={intent['intent']} action={intent['action']} "
              f"name={intent['customer_name']} amount={intent['amount']} when={intent['when']}")
        print(f"  -> {cmd!r}" if cmd else f"  reply={intent['reply']!r}")
    text, used = ai.support(
        "You are a support assistant for a credit-book app. Answer in one sentence.",
        [{"role": "user", "content": "[language: en]\nWhat is my plan?"}],
        [{"name": "get_account_status", "strict": True, "description": "This business's plan and trial.",
          "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}}],
        lambda name, args: json.dumps({"plan": "trial", "trial_ends": "2026-12-24"}),
    )
    print(f"\nsupport: {text!r} (tools: {used})")


if __name__ == "__main__":
    main()

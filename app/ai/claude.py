"""Claude calls:
1. interpret(): free text the deterministic parser couldn't read -> a structured intent (never amounts or dates
   computed by the model: it copies what the owner said, and our code parses and validates it).
2. support(): the support agent's tool loop.
3. agent(): the shop assistant's tool loop (app/agent/): read-only tools answer, change tools only DRAFT a proposal
   that the owner confirms on screen.
4. read_bill(), see_items(), write_offer(): documents, shelf photos, offer text.
Everything else (money, dates, messages to customers) stays in plain code."""

import json
import logging
from collections.abc import Callable
from typing import Any, Protocol

import anthropic

from app.config import get_settings

log = logging.getLogger(__name__)
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# USD per million tokens (input, output). Cache reads cost 0.1x input, 5-minute cache writes 1.25x input.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
Meter = Callable[[int], None]  # receives the cost of one API call in 1/100 paise
MAX_TOOL_ROUNDS = 5
AGENT_TOOL_ROUNDS = 6


class AIError(Exception):
    pass


class AI(Protocol):
    def interpret(self, text: str, lang: str, customers: list[str], meter: Meter | None = None) -> dict[str, Any]: ...

    def read_bill(self, content: Any, shop: str, meter: Meter | None = None) -> dict[str, Any]: ...

    def support(self, system: str, messages: list[dict], tools: list[dict],
                run_tool: Callable[[str, dict], str], meter: Meter | None = None) -> tuple[str, list[str]]: ...

    def agent(self, system: str, messages: list[dict], tools: list[dict],
              run_tool: Callable[[str, dict], str], meter: Meter | None = None) -> tuple[str, list[str]]: ...


def cost_centipaise(model: str, usage: Any, usd_inr: float) -> int:
    """Cost of one response in 1/100 paise, from its usage block. Unknown models are priced as Opus (safe side)."""
    inp, out = PRICES.get(model, PRICES["claude-opus-5-5"])
    tokens_usd = ((getattr(usage, "input_tokens", 0) or 0) * inp
                  + (getattr(usage, "cache_read_input_tokens", 0) or 0) * inp * 0.1
                  + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * inp * 1.25
                  + (getattr(usage, "output_tokens", 0) or 0) * out) / 1_000_000
    return round(tokens_usd * usd_inr * 100 * 100)


ACTIONS = ["credit", "payment", "statement", "dues", "summary", "remind", "promise", "add_contact", "set_limit",
           "set_upi", "owner_task", "bill", "order", "undo", "help", "set_language", "add_lead", "leads",
           "follow_lead", "lead_won", "lead_lost", "show_pricelist", "plan", "none"]
_S = {"type": ["string", "null"]}
INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["command", "support", "chat"]},
        "action": {"type": "string", "enum": ACTIONS},
        "customer_name": _S, "amount": _S, "note": _S, "phone": _S, "when": _S, "vpa": _S, "task": _S,
        "language": {"type": ["string", "null"], "enum": ["en", "hi", "ta", "te", None]},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "qty": {"type": "string"}, "price": {"type": "string"}},
            "required": ["name", "qty", "price"], "additionalProperties": False}},
        "paid": {"type": "boolean"},
        "reply": _S,
    },
    "required": ["intent", "action", "customer_name", "amount", "note", "phone", "when", "vpa", "task", "language",
                 "items", "paid", "reply"],
    "additionalProperties": False,
}

INTERPRET_SYSTEM = """You read WhatsApp messages that small Indian shop owners send to BizSaathi, their credit-book \
assistant, and turn each one into a structured intent. Messages may be in English, Hindi, Tamil or Telugu, in \
native script or typed in English letters (Hinglish), and may be speech-to-text transcripts with errors.

intent:
- "command": the owner wants BizSaathi to do something. Set action and the fields it needs.
- "support": a question about how BizSaathi works, a problem ("why didn't my reminder go?"), a complaint, a refund \
or billing request, or asking for a human. Set action "none".
- "chat": greetings, thanks, small talk. Set action "none" and put a one-line friendly reply in "reply", in the \
owner's language, that ends by suggesting *help*.

Actions and fields (null for any field that doesn't apply):
- credit: customer took goods on credit (udhaar). customer_name, amount, note (what they bought).
- payment: customer paid the owner. customer_name, amount, note.
- statement: show one customer's account. customer_name.
- dues: list everyone who owes money.  summary: today's totals.  undo: cancel the last entry.  help: show help.
- remind: send a customer a payment reminder. customer_name, when (null = now).
- promise: customer promised to pay on a date. customer_name, when.
- add_contact: save a customer's phone number. customer_name, phone.
- set_limit: credit limit. customer_name, amount.   set_upi: owner's UPI ID. vpa.
- owner_task: remind the owner about something. when, task.
- bill: make a bill. customer_name, items [{name, qty, price}], paid (true only if already paid).
- set_language: reply language. language.
- order: a wholesale order on credit for a retailer. customer_name, items [{name, qty, price}].
- add_lead: a new enquiry from someone who is not a customer yet. customer_name (their name), phone, note.
- leads: list open enquiries.  follow_lead: next follow-up with an enquiry. customer_name, when.
- lead_won: the enquiry became a customer. customer_name.  lead_lost: close the enquiry. customer_name.
- show_pricelist: show the saved price list.  plan: show the owner's plan and this month's usage.

Rules:
- Copy numbers exactly as the owner said them, as digits ("500", "1.5 lakh", "2k"). Never add, multiply, \
convert or calculate anything. For bills, price is the price per unit as said; never compute totals.
- when: rewrite the time phrase in simple English that a date parser understands, without computing a date: \
"tomorrow 10am", "20 dec", "in 3 days", "monday 5pm", "today evening".
- customer_name: if the person clearly matches a name in the owner's customer list, use that exact spelling. \
Otherwise write the name as the owner wrote it.
- If you are unsure what the owner wants, use intent "support" so a helper can ask."""


class ClaudeAI:
    def __init__(self, model: str | None = None, client: anthropic.Anthropic | None = None,
                 interpret_model: str | None = None):
        s = get_settings()
        self.model = model or s.ai_model
        self.interpret_model = interpret_model or s.ai_interpret_model
        self.doc_model, self.doc_retry_model = s.ai_doc_model, s.ai_doc_retry_model
        self.agent_model = s.ai_agent_model
        self.usd_inr = s.usd_inr
        self.client = client or anthropic.Anthropic(timeout=30.0, max_retries=2)

    def _create(self, model: str, meter: Meter | None, **kw):
        # Haiku has no server-side refusal fallback: don't send `fallbacks` to it.
        extra = {} if model.startswith("claude-haiku") else {"betas": [FALLBACK_BETA], "fallbacks": "default"}
        try:
            resp = self.client.beta.messages.create(model=model, **extra, **kw)
        except anthropic.APIConnectionError as e:
            raise AIError(f"connection: {e}") from e
        except anthropic.RateLimitError as e:
            raise AIError("rate limited") from e
        except anthropic.APIStatusError as e:
            raise AIError(f"status {e.status_code}: {e.message}") from e
        if meter is not None:  # bill what was used, even if the answer turns out unusable
            meter(cost_centipaise(getattr(resp, "model", None) or model, resp.usage, self.usd_inr))
        if resp.stop_reason == "refusal":
            raise AIError("refused")
        if resp.stop_reason == "max_tokens":
            raise AIError("max_tokens")
        return resp

    def interpret(self, text: str, lang: str, customers: list[str], meter: Meter | None = None) -> dict[str, Any]:
        names = ", ".join(customers[:200]) or "(none yet)"
        resp = self._create(
            self.interpret_model, meter,
            max_tokens=4000,
            system=[{"type": "text", "text": INTERPRET_SYSTEM, "cache_control": {"type": "ephemeral"}}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": INTENT_SCHEMA}},
            messages=[{"role": "user", "content":
                       f"Owner's language: {lang}\nOwner's customers: {names}\n\nMessage:\n{text}"}],
        )
        raw = next(b.text for b in resp.content if b.type == "text")
        return json.loads(raw)

    def read_bill(self, content: Any, shop: str, meter: Meter | None = None) -> dict[str, Any]:
        """Copy a document (bill_photo.Content: image, PDF or text) into structured fields. Our code does the maths."""
        from app.ai import bill_photo

        def once(model: str) -> dict[str, Any]:
            resp = self._create(model, meter, **bill_photo.request(content, shop))
            try:
                return json.loads(next(b.text for b in resp.content if b.type == "text"))
            except (StopIteration, ValueError) as e:
                raise AIError("unreadable answer") from e

        later = bill_photo.rate_later(content) if isinstance(content, bill_photo.Content) else False
        retry = self.doc_retry_model if self.doc_retry_model != self.doc_model else ""
        try:
            first = once(self.doc_model)
        except AIError:
            if not retry:
                raise
            return once(retry)
        if not retry or not bill_photo.doubtful(first, later):
            return first
        try:
            second = once(retry)
        except AIError:
            return first
        return bill_photo.better(first, second, later)

    def see_items(self, images: list[bytes], names: list[str], meter: Meter | None = None,
                  one_product: bool = False) -> list[str]:
        """Product labels seen in shelf photos / video frames (or one product photo), for engines/places.py."""
        from app.ai import shelf

        return shelf.see(self, images, names, meter, one_product)

    def support(self, system: str, messages: list[dict], tools: list[dict],
                run_tool: Callable[[str, dict], str], meter: Meter | None = None) -> tuple[str, list[str]]:
        return self.tool_loop(self.model, system, messages, tools, run_tool, meter, effort="medium")

    def agent(self, system: str, messages: list[dict], tools: list[dict],
              run_tool: Callable[[str, dict], str], meter: Meter | None = None) -> tuple[str, list[str]]:
        """The shop assistant (app/agent/): cheap model, low effort, a few more rounds than support."""
        return self.tool_loop(self.agent_model, system, messages, tools, run_tool, meter, effort="low",
                              rounds=AGENT_TOOL_ROUNDS)

    def tool_loop(self, model: str, system: str, messages: list[dict], tools: list[dict],
                  run_tool: Callable[[str, dict], str], meter: Meter | None = None, effort: str = "medium",
                  rounds: int = MAX_TOOL_ROUNDS) -> tuple[str, list[str]]:
        """Manual tool loop: every tool call runs through run_tool (our code), results go back in one user message.
        The assistant's content (thinking blocks included) is passed back unchanged."""
        msgs = list(messages)
        used: list[str] = []
        for _ in range(rounds):
            resp = self._create(
                model, meter,
                max_tokens=8000,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                output_config={"effort": effort},
                tools=tools,
                messages=msgs,
            )
            calls = [b for b in resp.content if b.type == "tool_use"]
            if resp.stop_reason != "tool_use" or not calls:
                text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
                if not text:
                    raise AIError("empty answer")
                return text, used
            msgs.append({"role": "assistant", "content": resp.content})
            results = []
            for call in calls:
                used.append(call.name)
                try:
                    out, is_error = run_tool(call.name, dict(call.input)), False
                except Exception as e:  # noqa: BLE001 - report tool errors back to the model
                    log.exception("tool %s failed", call.name)
                    out, is_error = f"Error: {e}", True
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": out, "is_error": is_error})
            msgs.append({"role": "user", "content": results})
        raise AIError("too many tool rounds")


_ai: AI | None = None


OFFER_SYSTEM = """You write short WhatsApp offer messages for small Indian shops.
Rules (never break):
- Use ONLY facts from the owner's headline and details. Never invent prices, discounts, dates, stock or items.
- Copy every number (price, %, date, quantity) exactly as the owner wrote it. Do no arithmetic.
- No claims like "lowest price", "best in city", "guaranteed" unless the owner wrote them.
- No phone numbers, links or hashtags. At most 2 emojis. Friendly, simple words.
- Write in the requested language (en English, hi Hindi in Devanagari, ta Tamil script, te Telugu script).
- 1 to 3 short sentences, under 280 characters."""

OFFER_SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"],
                "additionalProperties": False}


def write_offer(ai: "ClaudeAI", shop: str, headline: str, details: str, lang: str, meter: Meter | None = None) -> str:
    """Draft an offer message. The owner always reviews and edits it before anything is sent."""
    resp = ai._create(
        ai.interpret_model, meter,
        max_tokens=2000,
        system=[{"type": "text", "text": OFFER_SYSTEM}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": OFFER_SCHEMA}},
        messages=[{"role": "user", "content": f"Language: {lang}\nShop: {shop}\nHeadline: {headline}\n"
                                               f"Details: {details}"}],
    )
    raw = next(b.text for b in resp.content if b.type == "text")
    return str(json.loads(raw)["text"]).strip()[:600]


def get_ai() -> AI | None:
    """The configured AI, or None when AI is switched off (the bot then works with typed commands only)."""
    global _ai
    if not get_settings().ai_enabled:
        return None
    if _ai is None:
        _ai = ClaudeAI()
    return _ai

"""Compare models on interpreting owner messages: accuracy and cost.

    .venv/Scripts/python -m app.scripts.ai_eval                       # Haiku 5.5 vs Opus 5.5
    .venv/Scripts/python -m app.scripts.ai_eval --models claude-haiku-5-5

Needs Claude credentials (`ant auth login` or ANTHROPIC_API_KEY). Costs about ₹1 for Haiku and ₹30 for Opus.
Pass mark for AI_INTERPRET_MODEL: >= 90% here AND no case where money/customer is wrong but the intent is a
command (those would reach the owner's Yes/No confirmation with wrong data). Add real messages from the logs
(anonymised) as they come in; every case must be one the plain parser can't read, or the AI never sees it.
"""

import argparse
from dataclasses import dataclass, field

from app.ai.claude import AI, AIError, ClaudeAI
from app.money import parse_amount

CUSTOMERS = ["Ramesh", "Suresh Kumar", "Lakshmi Stores", "Anand", "Meena", "रमेश", "முருகன்"]


@dataclass
class Case:
    text: str
    expect: dict  # intent, action, and optionally customer_name, amount, when (just present), language
    lang: str = "en"
    customers: list[str] = field(default_factory=lambda: CUSTOMERS)


CASES = [
    Case("how much does meena owe me", {"intent": "command", "action": "statement", "customer_name": "Meena"}),
    Case("kis kis ka paisa baaki hai", {"intent": "command", "action": "dues"}),
    Case("ramesh ko yaad dila do kal subah", {"intent": "command", "action": "remind", "customer_name": "Ramesh",
                                              "when": True}),
    Case("suresh said he will pay on 20th", {"intent": "command", "action": "promise",
                                             "customer_name": "Suresh Kumar", "when": True}),
    Case("delete the last entry i made a mistake", {"intent": "command", "action": "undo"}),
    Case("aaj ka hisaab batao", {"intent": "command", "action": "summary"}),
    Case("talk to me in tamil from now", {"intent": "command", "action": "set_language", "language": "ta"}),
    Case("रमेश ने आज पाँच सौ रुपये दिए", {"intent": "command", "action": "payment", "customer_name": "रमेश",
                                       "amount": 500_00}, lang="hi"),
    Case("why didn't ramesh get my reminder yesterday", {"intent": "support", "action": "none"}),
    Case("I was charged twice for my plan, I want my money back", {"intent": "support", "action": "none"}),
    Case("how do I send a bill to a customer", {"intent": "support", "action": "none"}),
    Case("can i talk to a real person", {"intent": "support", "action": "none"}),
    Case("thank you so much bhai", {"intent": "chat", "action": "none"}),
    Case("good morning", {"intent": "chat", "action": "none"}),
    Case("bill banao anand ke liye 2 kg sugar 45 ka aur 1 oil 160", {"intent": "command", "action": "bill",
                                                                       "customer_name": "Anand"}),
    Case("set credit limit 5000 for suresh", {"intent": "command", "action": "set_limit",
                                              "customer_name": "Suresh Kumar", "amount": 5000_00}),
    Case("my upi is lakshmi.shop@okhdfcbank", {"intent": "command", "action": "set_upi"}),
    Case("ramesh traders ka order das bori chawal 450 wala", {"intent": "command", "action": "order",
                                                              "customer_name": "Ramesh Traders"},
         customers=CUSTOMERS + ["Ramesh Traders"]),
    Case("new enquiry from priya, 98765 11122, wants 2bhk on rent", {"intent": "command", "action": "add_lead",
                                                                    "customer_name": "Priya"}),
    Case("priya flat le liya, ab customer hai", {"intent": "command", "action": "lead_won",
                                                "customer_name": "Priya"}),
    # speech-to-text style transcripts
    Case("ramesh paanch sau rupaye jama kiye", {"intent": "command", "action": "payment", "customer_name": "Ramesh",
                                                "amount": 500_00}),
    Case("anand ke 3 hazaar baaki the, aaj 1000 aaye", {"intent": "command", "action": "payment",
                                                         "customer_name": "Anand", "amount": 1000_00}),
    Case("meena didi ne pichhle hafte wala pura hisaab chuka diya", {"intent": "command", "action": "payment",
                                                                     "customer_name": "Meena", "amount": None}),
    Case("suresh kumar ka do hazaar paanch sau udhar", {"intent": "command", "action": "credit",
                                                        "customer_name": "Suresh Kumar", "amount": 2500_00}),
]


def score(case: Case, got: dict) -> tuple[bool, bool]:
    """(correct, dangerous): dangerous = a command with the wrong customer or amount."""
    e = case.expect
    ok = got.get("intent") == e["intent"] and got.get("action") == e["action"]
    wrong_data = False
    if "customer_name" in e and (got.get("customer_name") or "").casefold() != e["customer_name"].casefold():
        ok, wrong_data = False, True
    if "amount" in e and parse_amount(got.get("amount") or "") != e["amount"]:
        ok, wrong_data = False, True
    if e.get("when") and not got.get("when"):
        ok = False
    if "language" in e and got.get("language") != e["language"]:
        ok = False
    return ok, wrong_data and got.get("intent") == "command"


def evaluate(ai: AI, cases: list[Case] = CASES) -> dict:
    costs: list[int] = []
    passed, dangerous, failures = 0, 0, []
    for case in cases:
        try:
            got = ai.interpret(case.text, case.lang, case.customers, meter=costs.append)
        except AIError as e:
            got = {"error": str(e)}
        ok, bad = score(case, got)
        passed += ok
        dangerous += bad
        if not ok:
            failures.append((case.text, case.expect, got))
    total = sum(costs) / 100  # paise
    return {"cases": len(cases), "passed": passed, "accuracy": passed / len(cases), "dangerous": dangerous,
            "cost_paise": total, "paise_per_call": total / max(len(costs), 1), "failures": failures}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="claude-haiku-5-5,claude-opus-5-5")
    args = ap.parse_args()
    for model in args.models.split(","):
        r = evaluate(ClaudeAI(interpret_model=model.strip()))
        verdict = "PASS" if r["accuracy"] >= 0.9 and r["dangerous"] == 0 else "FAIL"
        print(f"\n{model}: {r['passed']}/{r['cases']} ({r['accuracy']:.0%}), dangerous {r['dangerous']}, "
              f"₹{r['cost_paise'] / 100:.2f} total, {r['paise_per_call']:.2f} paise/call -> {verdict}")
        for text, expect, got in r["failures"]:
            print(f"  ✗ {text!r}\n    expected {expect}\n    got      "
                  f"{ {k: got.get(k) for k in ('intent', 'action', 'customer_name', 'amount', 'when', 'error')} }")


if __name__ == "__main__":
    main()

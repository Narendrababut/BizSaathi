"""Bill photos: the cheap model reads first; the stronger model reads again only when the answer looks wrong."""
import json
from types import SimpleNamespace

import pytest

from app.ai import bill_photo
from app.ai.claude import AIError, ClaudeAI
from app.config import get_settings

GOOD = {"kind": "sales", "party": {"name": "Ramesh"}, "paid": False, "total": "1,150",
        "items": [{"name": "Drill machine", "qty": "1", "rate": "950"},
                  {"name": "Drill bits", "qty": "2", "rate": "100"}]}
WRONG_TOTAL = {**GOOD, "total": "2,000"}
EMPTY = {"kind": "unclear", "party": {}, "items": []}
USAGE = SimpleNamespace(input_tokens=2000, output_tokens=500, cache_read_input_tokens=0,
                        cache_creation_input_tokens=0)


def answer(raw):
    if raw == "refusal":
        return SimpleNamespace(stop_reason="refusal", content=[], usage=USAGE)
    text = raw if isinstance(raw, str) else json.dumps(raw)
    return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)], usage=USAGE)


def reader(*answers, retry="claude-sonnet-5-5"):
    calls = []

    def create(**kw):
        calls.append(kw)
        return answer(answers[len(calls) - 1])
    ai = ClaudeAI(client=SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))))
    ai.doc_model, ai.doc_retry_model = "claude-haiku-5-5", retry
    return ai, calls


PHOTO = bill_photo.Content("image", data=b"jpeg")


def test_defaults_are_haiku_then_sonnet():
    s = get_settings()
    assert (s.ai_doc_model, s.ai_doc_retry_model) == ("claude-haiku-5-5", "claude-sonnet-5-5")


def test_good_answer_from_haiku_is_used_without_a_second_read():
    ai, calls = reader(GOOD)
    costs = []
    assert ai.read_bill(PHOTO, "Kumar Tools", meter=costs.append) == GOOD
    assert [c["model"] for c in calls] == ["claude-haiku-5-5"]
    assert "fallbacks" not in calls[0] and len(costs) == 1  # Haiku has no server-side fallbacks


@pytest.mark.parametrize("first", [EMPTY, WRONG_TOTAL, "not json", "refusal",
                                   {**GOOD, "items": GOOD["items"] + [{"name": "", "qty": "1", "rate": "5"}]}])
def test_doubtful_answer_is_read_again_by_sonnet(first):
    ai, calls = reader(first, GOOD)
    costs = []
    assert ai.read_bill(PHOTO, "Kumar Tools", meter=costs.append) == GOOD
    assert [c["model"] for c in calls] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert calls[1]["fallbacks"] == "default"
    assert len(costs) == 2  # both reads are metered


def test_keeps_haiku_answer_when_sonnet_is_worse_or_fails():
    ai, _ = reader(WRONG_TOTAL, EMPTY)
    assert ai.read_bill(PHOTO, "x") == WRONG_TOTAL
    ai, _ = reader(WRONG_TOTAL, "refusal")
    assert ai.read_bill(PHOTO, "x") == WRONG_TOTAL


def test_no_retry_model_means_one_read():
    ai, calls = reader(EMPTY, retry="")
    assert ai.read_bill(PHOTO, "x") == EMPTY and len(calls) == 1
    ai, _ = reader("refusal", retry="")
    with pytest.raises(AIError):
        ai.read_bill(PHOTO, "x")


def test_visiting_card_with_a_name_is_not_read_twice():
    card = {"kind": "card", "party": {"name": "Suresh", "phone": "9876543210"}, "items": []}
    ai, calls = reader(card)
    assert ai.read_bill(PHOTO, "x") == card and len(calls) == 1

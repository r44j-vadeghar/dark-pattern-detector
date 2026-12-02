from __future__ import annotations

import pytest

from app.detector import Example, LabelledText, detect, evaluate, normalize


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("Flash sale ends in 09:59", "fake_urgency"),
        ("Only 2 left in stock", "scarcity"),
        ("14 people are viewing this right now", "scarcity"),
        ("No thanks, I prefer paying full price", "confirmshaming"),
        ("Convenience fee ₹49", "hidden_costs"),
        ("Create an account to continue to checkout", "forced_action"),
    ],
)
def test_rules_find_each_category(text: str, category: str) -> None:
    found = detect(text)
    assert found is not None
    assert found.category == category
    assert found.source == "rules"
    assert found.reasons


@pytest.mark.parametrize(
    "text", ["Add to cart", "Store open 10:00 to 20:00", "No thanks", "Sign in"]
)
def test_ordinary_text_is_not_flagged(text: str) -> None:
    assert detect(text) is None


def test_a_timer_that_restarts_on_reload_is_near_certain() -> None:
    plain = detect("Offer ends in 09:59")
    restarted = detect("Offer ends in 09:59", features={"resets_on_reload": True})
    assert plain is not None and restarted is not None
    assert restarted.confidence > plain.confidence
    assert restarted.confidence >= 0.95


def test_page_context_raises_confidence() -> None:
    bare = detect("Convenience fee ₹49")
    at_checkout = detect("Convenience fee ₹49", page={"is_checkout": True})
    assert bare is not None and at_checkout is not None
    assert at_checkout.confidence > bare.confidence


def _example(item_id: int, text: str, label: str) -> Example:
    return Example(item_id, text, normalize(text), label)


def test_a_learned_example_finds_a_missed_pattern_and_its_variants() -> None:
    examples = [_example(1, "3 others have this in their cart", "scarcity")]
    assert detect("5 others have this in their cart right now") is None
    learned = detect("5 others have this in their cart right now", examples=examples)
    assert learned is not None
    assert learned.category == "scarcity"
    assert learned.source == "learned"


def test_a_learned_negative_example_removes_a_false_positive() -> None:
    examples = [_example(1, "No hidden fees at checkout.", "none")]
    assert detect("There are no hidden fees at checkout.") is not None
    assert detect("There are no hidden fees at checkout.", examples=examples) is None


def test_evaluation_counts_hits_misses_and_false_alarms() -> None:
    items = [
        LabelledText("Only 2 left in stock", "scarcity"),
        LabelledText("2 others have this in their cart too", "scarcity"),
        LabelledText("No hidden fees at checkout, ever.", "none"),
        LabelledText("Add to cart", "none"),
    ]
    before = evaluate(items, [])
    after = evaluate(
        items,
        [
            _example(1, "3 others have this in their cart", "scarcity"),
            _example(2, "No hidden fees at checkout.", "none"),
        ],
    )
    assert before["recall"] == 0.5
    assert before["precision"] == 0.5
    assert after["recall"] == 1.0
    assert after["precision"] == 1.0

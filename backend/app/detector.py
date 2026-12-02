from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher

CATEGORIES = ("fake_urgency", "scarcity", "confirmshaming", "hidden_costs", "forced_action")
NONE_LABEL = "none"
LABELS = (*CATEGORIES, NONE_LABEL)
THRESHOLD = 0.5
SIMILARITY = 0.72
MAX_TEXT = 300


@dataclass(frozen=True)
class Rule:
    category: str
    pattern: re.Pattern[str]
    weight: float
    reason: str


def _rule(category: str, pattern: str, weight: float, reason: str) -> Rule:
    return Rule(category, re.compile(pattern, re.IGNORECASE), weight, reason)


RULES: tuple[Rule, ...] = (
    _rule(
        "fake_urgency",
        r"\b(offer|sale|deal|discount|price)s?\s+(ends?|expires?)\b",
        0.6,
        "Says the offer is about to end",
    ),
    _rule(
        "fake_urgency",
        r"\b(hurry|last chance|ends tonight|today only|limited[- ]time|act now|don't miss out)\b",
        0.5,
        "Pushes you to decide right now",
    ),
    _rule(
        "fake_urgency",
        r"\b\d{1,2}\s*:\s*\d{2}(\s*:\s*\d{2})?\b",
        0.25,
        "Shows a countdown",
    ),
    _rule(
        "scarcity",
        r"\bonly\s+\d+\s+(left|remaining|in stock|available)\b",
        0.7,
        "Claims very few items are left",
    ),
    _rule(
        "scarcity",
        r"\b\d+\s+(people|shoppers|others|customers|users)\s+"
        r"(are\s+)?(viewing|looking at|watching)\b",
        0.65,
        "Claims other people are looking at this right now",
    ),
    _rule(
        "scarcity",
        r"\b(selling fast|almost gone|low stock|limited stock|high demand|few left)\b",
        0.55,
        "Says stock is running out",
    ),
    _rule(
        "scarcity",
        r"\b\d+\s+(sold|bought)\s+in\s+the\s+last\b",
        0.5,
        "Uses recent sales to create pressure",
    ),
    _rule(
        "confirmshaming",
        r"^\s*no\b[\s,.!]*(thanks|thank you)?[\s,.!]*i('m|'d|'ll)?\s+"
        r"(don't|do not|prefer|hate|like|want|am|would|will|rather|not)\b",
        0.75,
        "The option to say no is worded to make you feel bad",
    ),
    _rule(
        "confirmshaming",
        r"\bi\s+(don't|do not)\s+(want|like|care about|need)\s+(to\s+)?"
        r"(save|saving|savings|discounts?|deals?|money|free)\b",
        0.7,
        "Says you don't care about saving if you decline",
    ),
    _rule(
        "confirmshaming",
        r"\b(prefer paying full price|i'd rather pay more|i would rather pay more|"
        r"i hate (saving|discounts|deals))\b",
        0.8,
        "Mocks you for declining the offer",
    ),
    _rule(
        "hidden_costs",
        r"\b(convenience|handling|platform|service|processing|booking|packaging|small order)\s+"
        r"(fee|charge)s?\b",
        0.55,
        "Adds a fee on top of the item price",
    ),
    _rule(
        "hidden_costs",
        r"\bhidden\s+(fee|charge|cost)s?\b",
        0.55,
        "Mentions hidden fees",
    ),
    _rule(
        "forced_action",
        r"\b(sign up|sign in|log in|login|register|create an account)\s+(to|before you)\s+"
        r"(continue|checkout|check out|proceed|view|see|buy|purchase|read)\b",
        0.7,
        "You must make an account to continue",
    ),
    _rule(
        "forced_action",
        r"\b(account|registration)\s+(is\s+)?required\b",
        0.6,
        "Requires an account",
    ),
)

AMOUNT = re.compile(r"(₹|rs\.?|inr|\$|€|£)\s*\d", re.IGNORECASE)


@dataclass(frozen=True)
class Example:
    item_id: int
    text: str
    normalized: str
    label: str


@dataclass(frozen=True)
class Detection:
    category: str
    confidence: float
    reasons: tuple[str, ...]
    source: str


def normalize(text: str) -> str:
    lowered = text.lower().replace("’", "'").replace("‘", "'")
    no_numbers = re.sub(r"\d+([.,]\d+)*", "#", lowered)
    words_only = re.sub(r"[^a-z#' ]+", " ", no_numbers)
    return re.sub(r"\s+", " ", words_only).strip()


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _noisy_or(weights: Iterable[float]) -> float:
    remaining = 1.0
    for weight in weights:
        remaining *= 1.0 - weight
    return 1.0 - remaining


def _feature_boosts(
    category: str, text: str, features: Mapping[str, bool], page: Mapping[str, bool]
) -> list[tuple[float, str]]:
    boosts: list[tuple[float, str]] = []
    if category == "fake_urgency":
        if features.get("resets_on_reload"):
            boosts.append(
                (0.9, "The timer started again when the page reloaded, so the deadline is not real")
            )
        elif features.get("ticking"):
            boosts.append((0.3, "The timer is counting down live on the page"))
    if category == "confirmshaming" and features.get("is_decline"):
        boosts.append((0.2, "It is the button or link for saying no"))
    if category == "hidden_costs" and page.get("is_checkout") and AMOUNT.search(text):
        boosts.append((0.3, "Shown at checkout with an amount added to the total"))
    if (
        category == "forced_action"
        and page.get("has_password_field")
        and not page.get("has_guest_option")
    ):
        boosts.append((0.3, "The page asks for a password and offers no guest checkout"))
    return boosts


def _rule_scores(
    text: str, features: Mapping[str, bool], page: Mapping[str, bool]
) -> dict[str, tuple[float, list[str]]]:
    matched: dict[str, list[Rule]] = {}
    for rule in RULES:
        if rule.pattern.search(text):
            matched.setdefault(rule.category, []).append(rule)
    scores: dict[str, tuple[float, list[str]]] = {}
    for category, rules in matched.items():
        boosts = _feature_boosts(category, text, features, page)
        weights = [rule.weight for rule in rules] + [weight for weight, _ in boosts]
        reasons = [rule.reason for rule in rules] + [reason for _, reason in boosts]
        scores[category] = (_noisy_or(weights), reasons)
    return scores


def _closest(normalized: str, examples: Iterable[Example]) -> tuple[Example | None, float]:
    best: Example | None = None
    best_score = 0.0
    for example in examples:
        score = similarity(normalized, example.normalized)
        if score > best_score:
            best, best_score = example, score
    return best, best_score


def detect(
    text: str,
    features: Mapping[str, bool] | None = None,
    page: Mapping[str, bool] | None = None,
    examples: Iterable[Example] = (),
) -> Detection | None:
    clean = text.replace("’", "'").replace("‘", "'").strip()
    if not 3 <= len(clean) <= MAX_TEXT:
        return None
    scores = _rule_scores(clean, features or {}, page or {})
    example, closeness = _closest(normalize(clean), examples)

    if example is not None and closeness >= SIMILARITY:
        if example.label == NONE_LABEL:
            return None
        rule_score, rule_reasons = scores.get(example.label, (0.0, []))
        learned = 0.55 + 0.4 * closeness
        reason = f'Matches an example a reviewer confirmed: "{example.text}"'
        return Detection(
            category=example.label,
            confidence=round(max(rule_score, learned), 2),
            reasons=(reason, *rule_reasons),
            source="learned",
        )

    if not scores:
        return None
    category, (score, reasons) = max(scores.items(), key=lambda item: item[1][0])
    if score < THRESHOLD:
        return None
    return Detection(
        category=category, confidence=round(score, 2), reasons=tuple(reasons), source="rules"
    )


@dataclass(frozen=True)
class LabelledText:
    text: str
    label: str


def evaluate(items: Iterable[LabelledText], examples: Iterable[Example]) -> dict[str, object]:
    learned = list(examples)
    per_category = {category: {"tp": 0, "fp": 0, "fn": 0} for category in CATEGORIES}
    correct = 0
    total = 0
    for item in items:
        total += 1
        found = detect(item.text, examples=learned)
        predicted = found.category if found else NONE_LABEL
        if predicted == item.label:
            correct += 1
            if predicted != NONE_LABEL:
                per_category[predicted]["tp"] += 1
            continue
        if predicted != NONE_LABEL:
            per_category[predicted]["fp"] += 1
        if item.label != NONE_LABEL:
            per_category[item.label]["fn"] += 1

    tp = sum(counts["tp"] for counts in per_category.values())
    fp = sum(counts["fp"] for counts in per_category.values())
    fn = sum(counts["fn"] for counts in per_category.values())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "test_size": total,
        "accuracy": round(correct / total, 3) if total else 0.0,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "per_category": per_category,
    }


def keep_innermost_strongest(
    hits: dict[str, Detection], parents: dict[str, str | None]
) -> set[str]:
    dropped: set[str] = set()
    for ref, hit in hits.items():
        ancestor = parents.get(ref)
        while ancestor is not None:
            outer = hits.get(ancestor)
            if outer is not None and outer.category == hit.category:
                dropped.add(ancestor if hit.confidence >= outer.confidence else ref)
            ancestor = parents.get(ancestor)
    return set(hits) - dropped

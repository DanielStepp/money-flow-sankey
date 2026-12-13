"""Categories for new bookings without Finanzguru: learned from the history and from Telegram answers."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..classify import FLOW, Classified
from ..load import Transaction, norm_party

__all__ = ["norm_party", "learn_mapping", "apply_mapping", "open_questions", "add_learned_rule", "Question"]
THRESHOLD = 0.8
MIN_KEY = 3


def learn_mapping(history: list[Transaction]) -> dict[str, tuple[str, str]]:
    """counterparty key -> (category, subcategory) Finanzguru gave it in >= 80 % of its bookings."""
    per: dict[str, Counter] = defaultdict(Counter)
    for t in history:
        if t.category and t.counterparty:
            per[norm_party(t.counterparty)][(t.category, t.subcategory)] += 1
    out = {}
    for party, c in per.items():
        (cat, n) = c.most_common(1)[0]
        if n / sum(c.values()) >= THRESHOLD:
            out[party] = cat
    return out


def apply_mapping(items: list[Classified], mapping: dict[str, tuple[str, str]]) -> list[Classified]:
    out = []
    for k in items:
        hit = mapping.get(norm_party(k.t.counterparty)) if k.kind == FLOW and k.category == "Uncategorized" else None
        out.append(replace(k, category=hit[0], subcategory=hit[1], reason="learned from history") if hit else k)
    return out


@dataclass
class Question:
    party_norm: str
    counterparty: str
    examples: list[Transaction] = field(default_factory=list)


def open_questions(items: list[Classified]) -> list[Question]:
    qs: dict[str, Question] = {}
    for k in items:
        if k.kind != FLOW or k.category != "Uncategorized":
            continue
        key = norm_party(k.t.counterparty)
        if len(key) < MIN_KEY:  # "—", non-Latin names: a rule "^" would match every booking
            continue
        qs.setdefault(key, Question(key, k.t.counterparty)).examples.append(k.t)
    return list(qs.values())


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def add_learned_rule(path: Path, party_norm: str, category: str, subcategory: str = "") -> None:
    """Append a rule matching this counterparty key (learned.toml, loaded after config.toml rules)."""
    block = (f"\n[[rule]]\nmatch = {_q('^' + party_norm)}\nfield = \"counterparty_norm\"\n"
             f"category = {_q(category)}\n")
    if subcategory:
        block += f"subcategory = {_q(subcategory)}\n"
    if category.strip().lower() not in ("internal", "transfer"):
        block += "keep_transfer = true\n"  # own-account transfers (e.g. PayPal debits) stay transfers
    with open(path, "a", encoding="utf-8") as f:
        f.write(block)

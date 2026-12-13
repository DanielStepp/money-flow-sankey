"""Categories for new bookings without Finanzguru: learned from the history and from Telegram answers."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..classify import BEWEGUNG, Klassifiziert
from ..load import Transaction, norm_party

__all__ = ["norm_party", "learn_mapping", "apply_mapping", "open_questions", "add_learned_rule", "Question"]
SCHWELLE = 0.8
MIN_KEY = 3


def learn_mapping(history: list[Transaction]) -> dict[str, tuple[str, str]]:
    """counterparty key -> (category, subcategory) Finanzguru gave it in >= 80 % of its bookings."""
    per: dict[str, Counter] = defaultdict(Counter)
    for t in history:
        if t.kategorie and t.gegenpartei:
            per[norm_party(t.gegenpartei)][(t.kategorie, t.unterkategorie)] += 1
    out = {}
    for party, c in per.items():
        (kat, n) = c.most_common(1)[0]
        if n / sum(c.values()) >= SCHWELLE:
            out[party] = kat
    return out


def apply_mapping(items: list[Klassifiziert], mapping: dict[str, tuple[str, str]]) -> list[Klassifiziert]:
    out = []
    for k in items:
        hit = mapping.get(norm_party(k.t.gegenpartei)) if k.art == BEWEGUNG and k.kategorie == "Unkategorisiert" else None
        out.append(replace(k, kategorie=hit[0], unterkategorie=hit[1], grund="gelernt aus Historie") if hit else k)
    return out


@dataclass
class Question:
    party_norm: str
    gegenpartei: str
    beispiele: list[Transaction] = field(default_factory=list)


def open_questions(items: list[Klassifiziert]) -> list[Question]:
    qs: dict[str, Question] = {}
    for k in items:
        if k.art != BEWEGUNG or k.kategorie != "Unkategorisiert":
            continue
        key = norm_party(k.t.gegenpartei)
        if len(key) < MIN_KEY:  # "—", non-Latin names: a rule "^" would match every booking
            continue
        qs.setdefault(key, Question(key, k.t.gegenpartei)).beispiele.append(k.t)
    return list(qs.values())


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def add_learned_rule(path: Path, party_norm: str, kategorie: str, unterkategorie: str = "") -> None:
    """Append a rule matching this counterparty key (gelernt.toml, loaded after config.toml rules)."""
    block = (f"\n[[regel]]\nmatch = {_q('^' + party_norm)}\nfeld = \"gegenpartei_norm\"\n"
             f"kategorie = {_q(kategorie)}\n")
    if unterkategorie:
        block += f"unterkategorie = {_q(unterkategorie)}\n"
    if kategorie.strip().lower() not in ("intern", "umbuchung"):
        block += "umbuchung_behalten = true\n"  # own-account transfers (e.g. PayPal debits) stay transfers
    with open(path, "a", encoding="utf-8") as f:
        f.write(block)

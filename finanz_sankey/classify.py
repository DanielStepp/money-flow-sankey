"""Decide for every booking: income, expense, saving or internal transfer."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .load import Transaction

# Default hints; all overridable in config.toml.
SPAR_MUSTER = r"trade ?republic|coinbase|scalable|bitpanda|tagesgeld|festgeld|sparplan|depot|wertpapier|sparkonto"
ZINS_MUSTER = r"zins|dividende|ausschuettung|ausschüttung|interest|saveback|round ?up"
INVEST_MUSTER = r"kauf|verkauf|sparplan|order|wertpapier|buy|sell|trade|ausführung|ausfuehrung"
DOPPEL_HINWEIS = r"kreditkart|paypal|amex|american express|easybank|visa|mastercard|klarna"

INTERN = "intern"
SPAREN = "sparen"
BEWEGUNG = "bewegung"  # income or expense; decided by the net sign of its category


@dataclass
class Konto:
    name: str
    kind: str = "konsum"  # konsum | spar
    iban: str = ""
    match: str = ""  # regex on account name / counterparty text

    def matches_own(self, konto: str, konto_name: str) -> bool:
        k = konto.replace(" ", "").upper()
        if self.iban and k == self.iban:
            return True
        if konto_name and konto_name.strip().lower() == self.name.lower():
            return True
        if self.match and re.search(self.match, f"{konto} {konto_name}", re.I):
            return True
        return False


@dataclass
class Regel:
    match: str
    kategorie: str
    unterkategorie: str = ""
    feld: str = "text"  # text | gegenpartei | gegenpartei_norm | zweck | gegen_iban
    betrag: str = ""  # "", "positiv", "negativ"
    # True: only re-categorise; own-account transfers stay transfers (e.g. a merchant rule
    # must not turn the giro side of a PayPal payment into a second expense)
    umbuchung_behalten: bool = False
    konto: str = ""  # optional regex: only bookings on matching own accounts
    ab: str = ""  # optional ISO date: rule only applies to bookings on/after this day
    # split: the fixed part (amount, sign of the booking) gets kategorie/unterkategorie,
    # the remainder goes to `rest` ("sparen" or a category name)
    fester_betrag: float = 0.0
    rest: str = ""
    rest_unterkategorie: str = ""

    def hits(self, t: Transaction) -> bool:
        if self.konto and not re.search(self.konto, f"{t.konto} {t.konto_name}", re.I):
            return False
        if self.ab and t.datum < date.fromisoformat(self.ab):
            return False
        return self._hits(t)

    def _hits(self, t: Transaction) -> bool:
        if self.betrag == "positiv" and t.betrag <= 0:
            return False
        if self.betrag == "negativ" and t.betrag >= 0:
            return False
        return re.search(self.match, getattr(t, self.feld), re.I) is not None


@dataclass
class Config:
    konten: list[Konto] = field(default_factory=list)
    regeln: list[Regel] = field(default_factory=list)
    eigene_namen: list[str] = field(default_factory=list)
    spar_muster: str = SPAR_MUSTER
    zins_muster: str = ZINS_MUSTER
    invest_muster: str = INVEST_MUSTER
    finanzguru_kategorien: bool = True
    spalten: dict[str, str] = field(default_factory=dict)
    bonus: dict = field(default_factory=dict)  # {match, faktor}: split salary payments into salary + bonus
    budget: dict = field(default_factory=dict)  # {sparziel: €/month, kategorien: {name: €/month}}
    vertraege: list[dict] = field(default_factory=list)  # [[vertrag]]: name, laufzeit_ende, kuendigungsfrist_monate, notiz, ignorieren

    @classmethod
    def load(cls, path: Path | None) -> "Config":
        if path is None or not path.exists():
            return cls()
        d = tomllib.loads(path.read_text(encoding="utf-8"))
        regeln = list(d.get("regel", []))
        gelernt = path.parent / "gelernt.toml"  # rules learned from Telegram answers, after own rules
        if gelernt.exists():
            regeln += tomllib.loads(gelernt.read_text(encoding="utf-8")).get("regel", [])
        return cls(
            konten=[Konto(**{**k, "iban": k.get("iban", "").replace(" ", "").upper()}) for k in d.get("konto", [])],
            regeln=[Regel(**r) for r in regeln],
            eigene_namen=d.get("eigene_namen", []),
            spar_muster=d.get("spar_muster", SPAR_MUSTER),
            zins_muster=d.get("zins_muster", ZINS_MUSTER),
            invest_muster=d.get("invest_muster", INVEST_MUSTER),
            finanzguru_kategorien=d.get("finanzguru_kategorien", True),
            spalten=d.get("spalten", {}),
            bonus=d.get("bonus", {}),
            vertraege=list(d.get("vertrag", [])),
            budget=d.get("budget", {}),
        )


@dataclass
class Klassifiziert:
    t: Transaction
    art: str  # INTERN | SPAREN | BEWEGUNG
    kategorie: str
    unterkategorie: str = ""
    grund: str = ""  # why — shown in the review CSV
    hinweis: str = ""

    @property
    def spar_betrag(self) -> float:
        """Positive = money moved into savings, negative = taken out."""
        return -self.t.betrag


def _source_kind(t: Transaction, cfg: Config) -> Konto | None:
    for k in cfg.konten:
        if k.matches_own(t.konto, t.konto_name):
            return k
    return None


def _target_account(t: Transaction, cfg: Config) -> Konto | None:
    if t.gegen_iban:
        for k in cfg.konten:
            if k.iban and k.iban == t.gegen_iban:
                return k
    for k in cfg.konten:
        if k.match and re.search(k.match, t.text, re.I):
            return k
    return None


def classify(t: Transaction, cfg: Config) -> Klassifiziert:
    src = _source_kind(t, cfg)
    src_kind = src.kind if src else "konsum"

    rule = next((r for r in cfg.regeln if r.hits(t)), None)
    cat_rule = rule
    if rule and rule.umbuchung_behalten:
        rule = None  # transfer detection below runs as if there were no rule
    if rule:
        kat = rule.kategorie.strip().lower()
        if kat in ("intern", "umbuchung"):
            return Klassifiziert(t, INTERN, "Umbuchung", rule.unterkategorie, f"Regel {rule.match!r}")
        if kat == "sparen":
            if src_kind == "spar":
                return Klassifiziert(t, INTERN, "Umbuchung", "", "Regel Sparen, Gegenseite auf Sparkonto")
            return Klassifiziert(t, SPAREN, "Sparen", rule.unterkategorie or "Sparen", f"Regel {rule.match!r}")

    tgt = _target_account(t, cfg)
    to_self = any(n.lower() in t.gegenpartei.lower() for n in cfg.eigene_namen if n)
    looks_saving = re.search(cfg.spar_muster, t.text, re.I) is not None
    is_transfer = tgt is not None or t.umbuchung or to_self

    if not rule and (is_transfer or (looks_saving and src_kind == "konsum")):
        tgt_kind = tgt.kind if tgt else ("spar" if looks_saving else "unbekannt")
        why = ("IBAN/Muster eigenes Konto" if tgt else "Finanzguru-Umbuchung" if t.umbuchung
               else "Überweisung an dich selbst" if to_self else "Spar-Muster")
        if src_kind == "konsum" and tgt_kind == "spar":
            ziel = tgt.name if tgt else _guess_saving_name(t.text)
            return Klassifiziert(t, SPAREN, "Sparen", ziel, why)
        if src_kind == "spar" and tgt_kind == "spar":
            return Klassifiziert(t, INTERN, "Umbuchung", "Spar ↔ Spar", why)
        if src_kind == "spar":
            return Klassifiziert(t, INTERN, "Umbuchung", "Gegenbuchung Sparkonto",
                                 why + " (wird auf dem Konsumkonto gezählt)")
        hinweis = "" if tgt else "Umbuchung ohne bekanntes Zielkonto: prüfen, ob es Sparen ist"
        return Klassifiziert(t, INTERN, "Umbuchung", "Konsum ↔ Konsum" if tgt else "unklar", why, hinweis)

    if not rule and src_kind == "spar":
        if t.betrag > 0 and re.search(cfg.zins_muster, t.text, re.I):
            return Klassifiziert(t, BEWEGUNG, "Kapitalerträge", "Zinsen/Dividenden", "Sparkonto, Zins-Muster")
        if re.search(cfg.invest_muster, t.text, re.I) or t.betrag > 0:
            return Klassifiziert(t, INTERN, "Umbuchung", "Wertpapierhandel", "Sparkonto, bleibt im Vermögen")

    if cat_rule:
        kat, sub, why = cat_rule.kategorie, cat_rule.unterkategorie, f"Regel {cat_rule.match!r}"
    elif cfg.finanzguru_kategorien and t.kategorie.strip().lower() == "sparen":
        return Klassifiziert(t, SPAREN, "Sparen", _guess_saving_name(t.text), "Finanzguru-Kategorie Sparen")
    elif cfg.finanzguru_kategorien and t.kategorie:
        kat, sub, why = t.kategorie, t.unterkategorie, "Finanzguru-Kategorie"
    else:
        kat, sub, why = "Unkategorisiert", "", "keine Regel"
    hinweis = ""
    if not cat_rule and re.search(DOPPEL_HINWEIS, t.text, re.I) and abs(t.betrag) >= 100:
        hinweis = ("Sammelabrechnung? Wenn das Konto selbst auch im Export ist, "
                   "als Regel 'intern' markieren, sonst doppelt gezählt")
    return Klassifiziert(t, BEWEGUNG, kat or "Unkategorisiert", sub, why, hinweis)


def _guess_saving_name(text: str) -> str:
    for pat, name in ((r"trade ?republic", "Trade Republic"), (r"coinbase", "Coinbase"),
                      (r"scalable", "Scalable Capital"), (r"bitpanda", "Bitpanda"),
                      (r"tagesgeld", "Tagesgeld"), (r"festgeld", "Festgeld")):
        if re.search(pat, text, re.I):
            return name
    return "Sparen (sonstige)"


PAYPAL_LASTSCHRIFT = r"pp\.\d+\.pp|paypal|ihr einkauf bei"


def classify_split(t: Transaction, cfg: Config) -> list[Klassifiziert]:
    """Like classify(), but a matching rule with `fester_betrag` splits the booking in two:
    the fixed part with the rule's category and the remainder as `rest` (runs before
    own-account transfer detection, e.g. Giro -> ZWEIT = club fee + reserve)."""
    from dataclasses import replace as dc_replace
    rule = next((r for r in cfg.regeln if r.hits(t)), None)
    if not rule or not rule.fester_betrag:
        return [classify(t, cfg)]
    sign = -1 if t.betrag < 0 else 1
    fix = round(sign * min(abs(rule.fester_betrag), abs(t.betrag)), 2)
    rest = round(t.betrag - fix, 2)
    why = f"Regel {rule.match!r} (aufgeteilt)"
    out = [Klassifiziert(dc_replace(t, betrag=fix), BEWEGUNG, rule.kategorie, rule.unterkategorie, why)]
    if rest:
        rt = dc_replace(t, betrag=rest)
        if rule.rest.strip().lower() == "sparen":
            out.append(Klassifiziert(rt, SPAREN, "Sparen", rule.rest_unterkategorie or "Sparen", why))
        else:
            out.append(Klassifiziert(rt, BEWEGUNG, rule.rest or "Unkategorisiert", rule.rest_unterkategorie, why))
    return out


def classify_all(txs: list[Transaction], cfg: Config) -> list[Klassifiziert]:
    return _check_paypal_debits([k for t in txs for k in classify_split(t, cfg)], cfg)


def _check_paypal_debits(items: list[Klassifiziert], cfg: Config) -> list[Klassifiziert]:
    """A PayPal debit on a bank account is a transfer to PayPal; the purchase itself is a
    booking on the PayPal account. If that booking is missing (export gap, split payment),
    the debit is the only trace of the purchase and counts as an expense instead."""
    from dataclasses import replace as dc_replace
    pp = [k for k in cfg.konten if "paypal" in k.name.lower()]
    if not pp:
        return items

    def on_paypal(t: Transaction) -> bool:
        return any(k.matches_own(t.konto, t.konto_name) for k in pp)

    pool = [k.t for k in items if k.art == BEWEGUNG and on_paypal(k.t)]
    used: set[int] = set()
    out: list[Klassifiziert] = []
    for k in items:
        t = k.t
        if k.art == INTERN and k.unterkategorie == "unklar" and not on_paypal(t):
            # a booking of the same amount on PayPal within a few days settles it, even without
            # a PayPal marker in the text (e.g. money sent to friends, refunds)
            hit = next((i for i, p in enumerate(pool) if i not in used
                        and abs(p.betrag - t.betrag) < 0.02 and abs((p.datum - t.datum).days) <= 5), None)
            if hit is not None:
                used.add(hit)
                k = Klassifiziert(t, INTERN, "Umbuchung", "PayPal-Abbuchung", "Gegenbuchung im PayPal-Konto")
            elif t.betrag < 0 and re.search(PAYPAL_LASTSCHRIFT, t.text, re.I):
                alt = classify(dc_replace(t, umbuchung=False), cfg)
                if alt.art != INTERN:
                    k = dc_replace(alt, grund=f"PayPal-Abbuchung ohne Gegenbuchung im PayPal-Konto; {alt.grund}")
        out.append(k)
    return out


def split_bonus(items: list[Klassifiziert], cfg: Config) -> list[Klassifiziert]:
    """Employers often pay the yearly bonus together with one monthly salary.
    A salary payment (matching cfg.bonus.match) that is more than `faktor` times the
    median of the other salary payments in a +-6 month window is split into the
    usual salary and a separate "Bonus" item."""
    if not cfg.bonus.get("match"):
        return items
    import statistics
    from dataclasses import replace as dc_replace
    pat = re.compile(cfg.bonus["match"], re.I)
    faktor = float(cfg.bonus.get("faktor", 1.3))
    sal = [k for k in items if k.art == BEWEGUNG and k.t.betrag > 0 and pat.search(k.t.text)
           and not re.search(r"auslagen|erstattung|spesen", k.t.text, re.I)]
    out: list[Klassifiziert] = []
    for k in items:
        if k in sal:
            peers = [o.t.betrag for o in sal if o is not k and abs((o.t.datum - k.t.datum).days) <= 190]
            if len(peers) >= 3:
                normal = statistics.median(peers)
                if k.t.betrag > faktor * normal:
                    out.append(Klassifiziert(dc_replace(k.t, betrag=round(normal, 2)), BEWEGUNG, "Einnahmen",
                                             "Gehalt", "Gehalt (Bonus abgetrennt)"))
                    out.append(Klassifiziert(dc_replace(k.t, betrag=round(k.t.betrag - normal, 2)), BEWEGUNG,
                                             "Einnahmen", "Bonus", f"über {faktor}× Median-Gehalt {normal:.0f} €"))
                    continue
            out.append(Klassifiziert(k.t, BEWEGUNG, "Einnahmen", "Gehalt", k.grund))
            continue
        out.append(k)
    return out

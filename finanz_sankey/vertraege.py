"""Contracts and fixed costs: recurring payments found in the bookings, plus deadlines from config.toml."""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from .classify import BEWEGUNG
from .load import norm_party

# name, typical gap in days, accepted median gap, months per step
INTERVALLE = (("monatlich", 30.44, (26, 35), 1), ("vierteljährlich", 91.31, (80, 100), 3),
              ("halbjährlich", 182.62, (170, 195), 6), ("jährlich", 365.25, (350, 380), 12))
FENSTER = 1200  # days of history looked at (three yearly payments fit)
MIN_ZAHLUNGEN = 3
REGELMAESSIG = 0.75  # share of gaps within ±30 % of the interval


@dataclass
class Vertrag:
    name: str
    key: str
    kategorie: str
    intervall: str
    betrag: float  # last payment, positive
    pro_monat: float
    pro_jahr: float
    letztes: date
    naechstes: date
    anzahl: int
    fehlt: bool = False  # expected payment is overdue
    vorher: float | None = None  # previous price, when it changed
    erhoeht_seit: date | None = None
    laufzeit_ende: date | None = None
    kuendigen_bis: date | None = None
    tage_bis_frist: int | None = None
    notiz: str = ""


def _plus_monate(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    for tag in (d.day, 30, 29, 28):
        try:
            return date(y, m, tag)
        except ValueError:
            continue
    raise ValueError(d)


def _merge_keys(keys: set[str]) -> dict[str, str]:
    """Same contract under a longer bank name ("netzanbieter" / "netzanbietergmbh") -> shortest key."""
    out = {}
    for k in sorted(keys, key=len):
        out[k] = next((s for s in out.values() if len(s) >= 5 and k.startswith(s)), k)
    return out


def _intervall(gaps: list[int]):
    med = statistics.median(gaps)
    for name, tage, (lo, hi), monate in INTERVALLE:
        if lo <= med <= hi:
            ok = sum(1 for g in gaps if abs(g - tage) <= tage * 0.3)
            return (name, tage, monate) if ok / len(gaps) >= REGELMAESSIG else None
    return None


def _preis(betraege: list[float], daten: list[date]):
    """(previous price, date of the increase) when the price changed after a stable phase; one-off
    amounts in between (partial month, refund) are not a price change."""
    last = betraege[-1]
    i = len(betraege) - 1
    while i > 0 and abs(betraege[i - 1] - last) < 0.005:
        i -= 1
    if i == 0:
        return None, None
    vorher = betraege[i - 1]
    stabil = i >= 2 and abs(betraege[i - 2] - vorher) < 0.005
    if not stabil or abs(last - vorher) < max(0.5, vorher * 0.01):
        return None, None
    return vorher, (daten[i] if last > vorher else None)


def _cfg_for(namen: list[str], key: str, cfg: list[dict]) -> dict | None:
    for c in cfg:
        if any(re.search(c.get("match", "^$"), s, re.I) for s in namen + [key]):
            return c
    return None


def erkennen(items, heute: date, cfg: list[dict] | None = None) -> list[Vertrag]:
    cfg = cfg or []
    seit = heute - timedelta(days=FENSTER)
    gruppen: dict[str, list] = defaultdict(list)
    for k in items:
        if k.art == BEWEGUNG and k.t.betrag < 0 and seit <= k.t.datum <= heute and k.t.gegenpartei:
            gruppen[norm_party(k.t.gegenpartei)].append(k)
    alias = _merge_keys({g for g in gruppen if g})
    merged: dict[str, list] = defaultdict(list)
    for g, ks in gruppen.items():
        if not g:
            continue
        c = _cfg_for([k.t.gegenpartei for k in ks], g, cfg)
        # a [[vertrag]] entry is the contract's identity: it joins different spellings of the payee
        merged[f"cfg:{norm_party(c['name'])}" if c and c.get("name") else alias[g]].extend(ks)

    out = []
    for key, ks in merged.items():
        pro_tag: dict[date, float] = defaultdict(float)
        for k in ks:
            pro_tag[k.t.datum] += -k.t.betrag
        daten = sorted(pro_tag)[-13:]
        if len(daten) < MIN_ZAHLUNGEN:
            continue
        iv = _intervall([(b - a).days for a, b in zip(daten, daten[1:])])
        if not iv:
            continue
        name_iv, tage, monate = iv
        betraege = [round(pro_tag[d], 2) for d in daten]
        med = statistics.median(betraege)
        if sum(1 for b in betraege[-6:] if b > med * 2 or b < med / 2) > 1:
            continue  # amounts all over the place: a shop, not a contract (one odd payment is fine)
        letztes = daten[-1]
        if (heute - letztes).days > 3 * tage:
            continue  # ended
        namen = [k.t.gegenpartei for k in ks]
        c = _cfg_for(namen, key, cfg) or {}
        if c.get("ignorieren"):
            continue
        naechstes = _plus_monate(letztes, monate)
        toleranz = 10 if monate == 1 else 20
        vorher, erhoeht = _preis(betraege, daten)
        v = Vertrag(
            name=c.get("name") or Counter(namen).most_common(1)[0][0],
            key=key,
            kategorie=max(ks, key=lambda k: k.t.datum).kategorie,
            intervall=name_iv,
            betrag=betraege[-1],
            pro_monat=betraege[-1] / monate,
            pro_jahr=betraege[-1] * 12 / monate,
            letztes=letztes,
            naechstes=naechstes,
            anzahl=len(pro_tag),
            fehlt=(heute - naechstes).days > toleranz,
            vorher=vorher,
            erhoeht_seit=erhoeht,
            notiz=c.get("notiz", ""),
        )
        if c.get("laufzeit_ende"):
            v.laufzeit_ende = date.fromisoformat(str(c["laufzeit_ende"]))
            if v.laufzeit_ende >= heute:
                v.kuendigen_bis = _plus_monate(v.laufzeit_ende, -int(c.get("kuendigungsfrist_monate", 1)))
                v.tage_bis_frist = (v.kuendigen_bis - heute).days
        out.append(v)
    return sorted(out, key=lambda v: -v.pro_monat)

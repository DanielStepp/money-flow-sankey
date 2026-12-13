"""Aggregate classified bookings into Sankey flows and summary tables."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from .classify import BEWEGUNG, INTERN, SPAREN, Klassifiziert

HUB = "Verfügbar"
SPAR_NODE = "Sparen"
REST_PLUS = "Kontostand gestiegen (nicht zugeordnet)"
REST_MINUS = "Aus Kontostand / Rücklagen"


@dataclass
class Flow:
    source: str  # node id
    target: str
    value: float


@dataclass
class Auswertung:
    von: date
    bis: date
    monate: int
    teiler: float  # 1 or monate (for monthly average)
    flows: list[Flow]
    labels: dict[str, str]  # node id -> label
    einnahmen: float
    ausgaben: float
    sparen: float
    rest: float
    monatlich: list[dict]
    top_gegenparteien: dict[str, list[tuple[str, float]]]
    pruefen: list[Klassifiziert] = field(default_factory=list)
    bonus: float = 0.0
    # fiscal-year view: bonus earned in this GJ but paid in October after it ends
    bonus_verdient: float | None = None
    bonus_verdient_info: str = ""

    @property
    def planbar(self) -> float:
        """Income you can plan with: everything except the yearly bonus."""
        return self.einnahmen - self.bonus

    @property
    def sparquote_ohne_bonus(self) -> float:
        """Saving rate from regular income, assuming the bonus is saved completely."""
        return (self.sparen + self.rest - self.bonus) / self.planbar if self.planbar else 0.0

    @property
    def sparquote(self) -> float:
        return self.sparen / self.einnahmen if self.einnahmen else 0.0

    @property
    def sparquote_inkl_rest(self) -> float:
        return (self.sparen + self.rest) / self.einnahmen if self.einnahmen else 0.0


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month + 1


def _unit(k: Klassifiziert, tiefe: int) -> tuple[str, str]:
    return (k.kategorie, k.unterkategorie if tiefe >= 2 else "")


def build(items: list[Klassifiziert], von: date | None = None, bis: date | None = None,
          tiefe: int = 2, pro_monat: bool = False) -> Auswertung:
    items = [k for k in items if (von is None or k.t.datum >= von) and (bis is None or k.t.datum <= bis)]
    if not items:
        raise ValueError("Keine Buchungen im gewählten Zeitraum")
    von = von or min(k.t.datum for k in items)
    bis = bis or max(k.t.datum for k in items)
    monate = months_between(von, bis)
    teiler = float(monate) if pro_monat else 1.0

    net: dict[tuple[str, str], float] = defaultdict(float)
    spar: dict[str, float] = defaultdict(float)
    for k in items:
        if k.art == BEWEGUNG:
            net[_unit(k, tiefe)] += k.t.betrag
        elif k.art == SPAREN:
            spar[k.unterkategorie or "Sparen"] += k.spar_betrag

    flows: list[Flow] = []
    labels: dict[str, str] = {HUB: HUB}

    def add(src: str, tgt: str, v: float, src_label: str | None = None, tgt_label: str | None = None):
        if v / teiler < 0.005:
            return
        labels.setdefault(src, src_label or src)
        labels.setdefault(tgt, tgt_label or tgt)
        flows.append(Flow(src, tgt, v / teiler))

    # Income: units with positive net (refunds inside an expense category also net out there).
    einnahmen = 0.0
    for (kat, sub), v in sorted(net.items(), key=lambda x: -x[1]):
        if v > 0:
            einnahmen += v
            add(f"in:{kat}:{sub}", HUB, v, src_label=sub or kat)

    # Expenses: hub -> main category -> subcategory.
    ausgaben = 0.0
    per_kat: dict[str, dict[str, float]] = defaultdict(dict)
    for (kat, sub), v in net.items():
        if v < 0:
            per_kat[kat][sub] = -v
    for kat, subs in sorted(per_kat.items(), key=lambda x: -sum(x[1].values())):
        total = sum(subs.values())
        ausgaben += total
        add(HUB, f"out:{kat}", total, tgt_label=kat)
        if tiefe >= 2 and not (len(subs) == 1 and "" in subs):
            for sub, v in sorted(subs.items(), key=lambda x: -x[1]):
                add(f"out:{kat}", f"out:{kat}:{sub}", v, tgt_label=sub or f"{kat} (ohne Unterkat.)")

    # Savings, per target account; net withdrawals become a source.
    sparen = sum(spar.values())
    einzahl = {z: v for z, v in spar.items() if v > 0}
    if einzahl:
        add(HUB, SPAR_NODE, sum(einzahl.values()))
        for z, v in sorted(einzahl.items(), key=lambda x: -x[1]):
            add(SPAR_NODE, f"spar:{z}", v, tgt_label=z)
    for z, v in spar.items():
        if v < 0:
            add(f"entnahme:{z}", HUB, -v, src_label=f"Entnahme {z}")

    rest = einnahmen - ausgaben - sparen
    if rest > 0:
        add(HUB, "rest", rest, tgt_label=REST_PLUS)
    elif rest < 0:
        add("rest", HUB, -rest, src_label=REST_MINUS)

    # Monthly table (always real sums, not averaged).
    # Same netting as above (refunds reduce their category), per month.
    m: dict[str, dict[str, float]] = defaultdict(lambda: {"einnahmen": 0.0, "ausgaben": 0.0, "sparen": 0.0})
    m_net: dict[str, dict[tuple[str, str], float]] = defaultdict(lambda: defaultdict(float))
    for k in items:
        key = k.t.datum.strftime("%Y-%m")
        if k.art == BEWEGUNG:
            m_net[key][_unit(k, tiefe)] += k.t.betrag
        elif k.art == SPAREN:
            m[key]["sparen"] += k.spar_betrag
    for key, units in m_net.items():
        for v in units.values():
            m[key]["einnahmen" if v > 0 else "ausgaben"] += abs(v)
    monatlich = []
    for key in sorted(m):
        row = m[key]
        row["rest"] = row["einnahmen"] - row["ausgaben"] - row["sparen"]
        row["sparquote"] = row["sparen"] / row["einnahmen"] if row["einnahmen"] else 0.0
        monatlich.append({"monat": key, **row})

    top: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for k in items:
        if k.art == BEWEGUNG and k.kategorie in per_kat:
            top[k.kategorie][k.t.gegenpartei or k.t.zweck[:40] or "?"] += -k.t.betrag
    top_gegenparteien = {
        kat: sorted(((g, v / teiler) for g, v in d.items() if v > 0), key=lambda x: -x[1])[:8]
        for kat, d in top.items()
    }

    pruefen = [k for k in items if k.hinweis or k.kategorie == "Unkategorisiert"
               or (k.art == INTERN and k.unterkategorie == "unklar")]

    bonus = sum(k.t.betrag for k in items if k.art == BEWEGUNG and k.unterkategorie == "Bonus")
    return Auswertung(von, bis, monate, teiler, flows, labels, einnahmen / teiler, ausgaben / teiler,
                      sparen / teiler, rest / teiler, monatlich, top_gegenparteien, pruefen, bonus / teiler)


def earned_bonus(items: list[Klassifiziert], gj: int) -> tuple[float | None, str]:
    """Bonus for fiscal year gj (Jul gj - Jun gj+1) is paid in the following fiscal year
    (October gj+1). Returns (total, info); total is None if it was not paid yet."""
    lo, hi = date(gj + 1, 7, 1), date(gj + 2, 6, 30)
    paid = [k for k in items if k.unterkategorie == "Bonus" and lo <= k.t.datum <= hi]
    if not paid:
        return None, f"noch nicht ausgezahlt (erwartet Okt. {gj + 1})"
    when = ", ".join(sorted({k.t.datum.strftime("%m/%Y") for k in paid}))
    return sum(k.t.betrag for k in paid), f"ausgezahlt {when}"


def kategorien(a: Auswertung) -> dict[str, float]:
    """Expense per main category, in the unit of the Auswertung (sum or per month)."""
    return {a.labels[f.target]: f.value for f in a.flows if f.source == HUB and f.target.startswith("out:")}


def je_monat(a: Auswertung, v: float) -> float:
    return v if a.teiler > 1 else v / a.monate


def geschaeftsjahre(items: list[Klassifiziert], last: date) -> list[tuple[str, Auswertung]]:
    """One Auswertung (monthly averages) per fiscal year Jul-Jun that has data."""
    first = min(k.t.datum for k in items)
    start = first.year if first.month >= 7 else first.year - 1
    if first > date(start, 7, 1):  # skip an incomplete first year
        start += 1
    out = []
    for gj in range(start, last.year + 1):
        von, bis = date(gj, 7, 1), date(gj + 1, 6, 30)
        if von > last:
            break
        label = f"GJ {gj}/{str(gj + 1)[2:]}"
        if bis > last:
            bis = date(last.year, last.month, 1) - timedelta(days=1)
            if bis < von:
                break
            label += f" (bis {bis:%m/%Y})"
        a = build(items, von, bis, tiefe=1, pro_monat=True)
        a.bonus_verdient, a.bonus_verdient_info = earned_bonus(items, gj)
        out.append((label, a))
    return out


def soll(a: Auswertung, budget: dict) -> tuple[list[Flow], dict[str, str], dict]:
    """Planned money flow per month from [budget]: netto -> category budgets, savings, buffer.
    netto defaults to the plannable income (without bonus) of the Auswertung."""
    kat = budget.get("kategorien", {})
    netto = float(budget.get("netto") or je_monat(a, a.planbar))
    spar = float(budget.get("sparziel", 0))
    puffer = float(budget.get("puffer", 0))
    plaene = budget.get("sparplaene", {})
    flows: list[Flow] = []
    labels = {HUB: HUB}

    def add(src, tgt, v, sl=None, tl=None):
        if v < 0.5:
            return
        labels.setdefault(src, sl or src)
        labels.setdefault(tgt, tl or tgt)
        flows.append(Flow(src, tgt, v))

    add("in:Netto:", HUB, netto, sl="Netto-Gehalt (ohne Bonus)")
    for k, v in sorted(kat.items(), key=lambda x: -x[1]):
        add(HUB, f"out:{k}", float(v), tl=k)
    if spar:
        add(HUB, SPAR_NODE, spar)
        rest_spar = spar - sum(plaene.values())
        for name, v in sorted(plaene.items(), key=lambda x: -x[1]):
            add(SPAR_NODE, f"spar:{name}", float(v), tl=name)
        if plaene and rest_spar > 0.5:
            add(SPAR_NODE, "spar:frei", rest_spar, tl="noch nicht verplant")
    if puffer:
        add(HUB, "rest", puffer, tl="Puffer")
    frei = netto - sum(kat.values()) - spar - puffer
    if frei > 0.5:
        add(HUB, "frei", frei, tl="nicht verplant")
    elif frei < -0.5:
        add("luecke", HUB, -frei, sl="Lücke (aus Guthaben)")
    info = {"netto": netto, "ausgaben": float(sum(kat.values())), "sparen": spar, "puffer": puffer,
            "frei": frei, "sparplaene": float(sum(plaene.values()))}
    return flows, labels, info

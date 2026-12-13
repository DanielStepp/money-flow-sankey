"""Aggregate classified bookings into Sankey flows and summary tables."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from .classify import FLOW, INTERNAL, SAVING, Classified

HUB = "Available"
SAVINGS_NODE = "Savings"
REMAINDER_PLUS = "Left on accounts (unassigned)"
REMAINDER_MINUS = "From balance / reserves"


@dataclass
class Flow:
    source: str  # node id
    target: str
    value: float


@dataclass
class Summary:
    start: date
    end: date
    months: int
    divisor: float  # 1 or monate (for monthly average)
    flows: list[Flow]
    labels: dict[str, str]  # node id -> label
    income: float
    expenses: float
    savings: float
    remainder: float
    monthly: list[dict]
    top_counterparties: dict[str, list[tuple[str, float]]]
    review: list[Classified] = field(default_factory=list)
    bonus: float = 0.0
    # fiscal-year view: bonus earned in this fiscal year but paid in the next one (optional)
    bonus_earned: float | None = None
    bonus_earned_info: str = ""
    fy: int | None = None

    @property
    def plannable(self) -> float:
        """Income you can plan with: everything except the yearly bonus."""
        return self.income - self.bonus

    @property
    def savings_rate_excl_bonus(self) -> float:
        """Saving rate from regular income, assuming the bonus is saved completely."""
        return (self.savings + self.remainder - self.bonus) / self.plannable if self.plannable else 0.0

    @property
    def savings_rate(self) -> float:
        return self.savings / self.income if self.income else 0.0

    @property
    def savings_rate_incl_remainder(self) -> float:
        return (self.savings + self.remainder) / self.income if self.income else 0.0


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month + 1


def _unit(k: Classified, depth: int) -> tuple[str, str]:
    return (k.category, k.subcategory if depth >= 2 else "")


def build(items: list[Classified], start: date | None = None, end: date | None = None,
          depth: int = 2, per_month: bool = False) -> Summary:
    items = [k for k in items if (start is None or k.t.booking_date >= start) and (end is None or k.t.booking_date <= end)]
    if not items:
        raise ValueError("No bookings in the selected period")
    start = start or min(k.t.booking_date for k in items)
    end = end or max(k.t.booking_date for k in items)
    months = months_between(start, end)
    divisor = float(months) if per_month else 1.0

    net: dict[tuple[str, str], float] = defaultdict(float)
    saved: dict[str, float] = defaultdict(float)
    for k in items:
        if k.kind == FLOW:
            net[_unit(k, depth)] += k.t.amount
        elif k.kind == SAVING:
            saved[k.subcategory or "Savings"] += k.saving_amount

    flows: list[Flow] = []
    labels: dict[str, str] = {HUB: HUB}

    def add(src: str, tgt: str, v: float, src_label: str | None = None, tgt_label: str | None = None):
        if v / divisor < 0.005:
            return
        labels.setdefault(src, src_label or src)
        labels.setdefault(tgt, tgt_label or tgt)
        flows.append(Flow(src, tgt, v / divisor))

    # Income: units with positive net (refunds inside an expense category also net out there).
    income = 0.0
    for (cat, sub), v in sorted(net.items(), key=lambda x: -x[1]):
        if v > 0:
            income += v
            add(f"in:{cat}:{sub}", HUB, v, src_label=sub or cat)

    # Expenses: hub -> main category -> subcategory.
    expenses = 0.0
    per_cat: dict[str, dict[str, float]] = defaultdict(dict)
    for (cat, sub), v in net.items():
        if v < 0:
            per_cat[cat][sub] = -v
    for cat, subs in sorted(per_cat.items(), key=lambda x: -sum(x[1].values())):
        total = sum(subs.values())
        expenses += total
        add(HUB, f"out:{cat}", total, tgt_label=cat)
        if depth >= 2 and not (len(subs) == 1 and "" in subs):
            for sub, v in sorted(subs.items(), key=lambda x: -x[1]):
                add(f"out:{cat}", f"out:{cat}:{sub}", v, tgt_label=sub or f"{cat} (no subcategory)")

    # Savings, per target account; net withdrawals become a source.
    savings = sum(saved.values())
    deposits = {z: v for z, v in saved.items() if v > 0}
    if deposits:
        add(HUB, SAVINGS_NODE, sum(deposits.values()))
        for z, v in sorted(deposits.items(), key=lambda x: -x[1]):
            add(SAVINGS_NODE, f"save:{z}", v, tgt_label=z)
    for z, v in saved.items():
        if v < 0:
            add(f"withdrawal:{z}", HUB, -v, src_label=f"Withdrawal {z}")

    remainder = income - expenses - savings
    if remainder > 0:
        add(HUB, "remainder", remainder, tgt_label=REMAINDER_PLUS)
    elif remainder < 0:
        add("remainder", HUB, -remainder, src_label=REMAINDER_MINUS)

    # Monthly table (always real sums, not averaged).
    # Same netting as above (refunds reduce their category), per month.
    m: dict[str, dict[str, float]] = defaultdict(lambda: {"income": 0.0, "expenses": 0.0, "savings": 0.0})
    m_net: dict[str, dict[tuple[str, str], float]] = defaultdict(lambda: defaultdict(float))
    for k in items:
        key = k.t.booking_date.strftime("%Y-%m")
        if k.kind == FLOW:
            m_net[key][_unit(k, depth)] += k.t.amount
        elif k.kind == SAVING:
            m[key]["savings"] += k.saving_amount
    for key, units in m_net.items():
        for v in units.values():
            m[key]["income" if v > 0 else "expenses"] += abs(v)
    monthly = []
    for key in sorted(m):
        row = m[key]
        row["remainder"] = row["income"] - row["expenses"] - row["savings"]
        row["savings_rate"] = row["savings"] / row["income"] if row["income"] else 0.0
        monthly.append({"month": key, **row})

    top: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for k in items:
        if k.kind == FLOW and k.category in per_cat:
            top[k.category][k.t.counterparty or k.t.purpose[:40] or "?"] += -k.t.amount
    top_counterparties = {
        cat: sorted(((g, v / divisor) for g, v in d.items() if v > 0), key=lambda x: -x[1])[:8]
        for cat, d in top.items()
    }

    review = [k for k in items if k.hint or k.category == "Uncategorized"
               or (k.kind == INTERNAL and k.subcategory == "unclear")]

    bonus = sum(k.t.amount for k in items if k.kind == FLOW and k.subcategory == "Bonus")
    return Summary(start, end, months, divisor, flows, labels, income / divisor, expenses / divisor,
                      savings / divisor, remainder / divisor, monthly, top_counterparties, review, bonus / divisor)


def fy_range(fy: int, start_month: int = 1) -> tuple[date, date]:
    """First and last day of fiscal year `fy` (calendar year when start_month is 1)."""
    s = date(fy, start_month, 1)
    return s, date(fy + 1, start_month, 1) - timedelta(days=1)


def fy_label(fy: int, start_month: int = 1) -> str:
    return f"FY {fy}" if start_month == 1 else f"FY {fy}/{str(fy + 1)[2:]}"


def earned_bonus(items: list[Classified], fy: int, start_month: int = 1) -> tuple[float | None, str]:
    """For employers that pay the bonus for a fiscal year in the following one: bonus items paid
    during fiscal year fy+1. Returns (total, info); total is None if nothing was paid yet."""
    lo, hi = fy_range(fy + 1, start_month)
    paid = [k for k in items if k.subcategory == "Bonus" and lo <= k.t.booking_date <= hi]
    if not paid:
        return None, "not paid yet"
    when = ", ".join(sorted({k.t.booking_date.strftime("%Y-%m") for k in paid}))
    return sum(k.t.amount for k in paid), f"paid {when}"


def categories(a: Summary) -> dict[str, float]:
    """Expense per main category, in the unit of the Summary (sum or per month)."""
    return {a.labels[f.target]: f.value for f in a.flows if f.source == HUB and f.target.startswith("out:")}


def monthly_value(a: Summary, v: float) -> float:
    return v if a.divisor > 1 else v / a.months


def fiscal_years(items: list[Classified], last: date, start_month: int = 1,
                 bonus_next_year: bool = False) -> list[tuple[str, Summary]]:
    """One Summary (monthly averages) per fiscal year that has data; the running one ends
    with the last complete month."""
    first = min(k.t.booking_date for k in items)
    start_fy = first.year if first.month >= start_month else first.year - 1
    if first > date(start_fy, start_month, 1):  # skip an incomplete first year
        start_fy += 1
    out = []
    for fy in range(start_fy, last.year + 1):
        start, end = fy_range(fy, start_month)
        if start > last:
            break
        label = fy_label(fy, start_month)
        if end > last:
            end = date(last.year, last.month, 1) - timedelta(days=1)
            if end < start:
                break
            label += f" (to {end:%Y-%m})"
        a = build(items, start, end, depth=1, per_month=True)
        a.fy = fy
        if bonus_next_year:
            a.bonus_earned, a.bonus_earned_info = earned_bonus(items, fy, start_month)
        out.append((label, a))
    return out


def plan(a: Summary, budget: dict) -> tuple[list[Flow], dict[str, str], dict]:
    """Planned money flow per month from [budget]: net -> category budgets, savings, buffer.
    net defaults to the plannable income (without bonus) of the Summary."""
    cat = budget.get("categories", {})
    net = float(budget.get("net") or monthly_value(a, a.plannable))
    saved = float(budget.get("savings_target", 0))
    buffer = float(budget.get("buffer", 0))
    plans = budget.get("savings_plans", {})
    flows: list[Flow] = []
    labels = {HUB: HUB}

    def add(src, tgt, v, sl=None, tl=None):
        if v < 0.5:
            return
        labels.setdefault(src, sl or src)
        labels.setdefault(tgt, tl or tgt)
        flows.append(Flow(src, tgt, v))

    add("in:Net:", HUB, net, sl="Net salary (excl. bonus)")
    for k, v in sorted(cat.items(), key=lambda x: -x[1]):
        add(HUB, f"out:{k}", float(v), tl=k)
    if saved:
        add(HUB, SAVINGS_NODE, saved)
        unplanned_savings = saved - sum(plans.values())
        for name, v in sorted(plans.items(), key=lambda x: -x[1]):
            add(SAVINGS_NODE, f"save:{name}", float(v), tl=name)
        if plans and unplanned_savings > 0.5:
            add(SAVINGS_NODE, "save:unplanned", unplanned_savings, tl="not yet planned")
    if buffer:
        add(HUB, "remainder", buffer, tl="Buffer")
    unplanned = net - sum(cat.values()) - saved - buffer
    if unplanned > 0.5:
        add(HUB, "unplanned", unplanned, tl="unplanned")
    elif unplanned < -0.5:
        add("gap", HUB, -unplanned, sl="Gap (paid from balance)")
    info = {"net": net, "expenses": float(sum(cat.values())), "savings": saved, "buffer": buffer,
            "unplanned": unplanned, "savings_plans": float(sum(plans.values()))}
    return flows, labels, info

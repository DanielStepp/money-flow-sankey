"""Contracts and fixed costs: recurring payments found in the bookings, plus deadlines from config.toml."""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from .classify import FLOW
from .load import norm_party

# name, typical gap in days, accepted median gap, months per step
INTERVALS = (("monthly", 30.44, (26, 35), 1), ("quarterly", 91.31, (80, 100), 3),
             ("half-yearly", 182.62, (170, 195), 6), ("yearly", 365.25, (350, 380), 12))
WINDOW_DAYS = 1200  # days of history looked at (three yearly payments fit)
MIN_PAYMENTS = 3
REGULARITY = 0.75  # share of gaps within ±30 % of the interval


@dataclass
class Contract:
    name: str
    key: str
    category: str
    interval: str
    amount: float  # last payment, positive
    per_month: float
    per_year: float
    last_paid: date
    next_due: date
    count: int
    missing: bool = False  # expected payment is overdue
    previous: float | None = None  # previous price, when it changed
    increased_since: date | None = None
    term_end: date | None = None
    cancel_by: date | None = None
    days_to_deadline: int | None = None
    note: str = ""


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    for dom in (d.day, 30, 29, 28):
        try:
            return date(y, m, dom)
        except ValueError:
            continue
    raise ValueError(d)


def _merge_keys(keys: set[str]) -> dict[str, str]:
    """Same contract under a longer bank name ("isp" / "ispgmbh") -> shortest key."""
    out = {}
    for k in sorted(keys, key=len):
        out[k] = next((s for s in out.values() if len(s) >= 5 and k.startswith(s)), k)
    return out


def _interval(gaps: list[int]):
    med = statistics.median(gaps)
    for name, days, (lo, hi), months in INTERVALS:
        if lo <= med <= hi:
            ok = sum(1 for g in gaps if abs(g - days) <= days * 0.3)
            return (name, days, months) if ok / len(gaps) >= REGULARITY else None
    return None


def _price_change(amounts: list[float], dates: list[date]):
    """(previous price, date of the increase) when the price changed after a stable phase; one-off
    amounts in between (partial month, refund) are not a price change."""
    last = amounts[-1]
    i = len(amounts) - 1
    while i > 0 and abs(amounts[i - 1] - last) < 0.005:
        i -= 1
    if i == 0:
        return None, None
    previous = amounts[i - 1]
    stable = i >= 2 and abs(amounts[i - 2] - previous) < 0.005
    if not stable or abs(last - previous) < max(0.5, previous * 0.01):
        return None, None
    return previous, (dates[i] if last > previous else None)


def _cfg_for(names: list[str], key: str, cfg: list[dict]) -> dict | None:
    for c in cfg:
        if any(re.search(c.get("match", "^$"), s, re.I) for s in names + [key]):
            return c
    return None


def detect(items, today: date, cfg: list[dict] | None = None) -> list[Contract]:
    cfg = cfg or []
    since = today - timedelta(days=WINDOW_DAYS)
    groups: dict[str, list] = defaultdict(list)
    for k in items:
        if k.kind == FLOW and k.t.amount < 0 and since <= k.t.booking_date <= today and k.t.counterparty:
            groups[norm_party(k.t.counterparty)].append(k)
    alias = _merge_keys({g for g in groups if g})
    merged: dict[str, list] = defaultdict(list)
    for g, ks in groups.items():
        if not g:
            continue
        c = _cfg_for([k.t.counterparty for k in ks], g, cfg)
        # a [[contract]] entry is the contract's identity: it joins different spellings of the payee
        merged[f"cfg:{norm_party(c['name'])}" if c and c.get("name") else alias[g]].extend(ks)

    out = []
    for key, ks in merged.items():
        per_day: dict[date, float] = defaultdict(float)
        for k in ks:
            per_day[k.t.booking_date] += -k.t.amount
        dates = sorted(per_day)[-13:]
        if len(dates) < MIN_PAYMENTS:
            continue
        iv = _interval([(b - a).days for a, b in zip(dates, dates[1:])])
        if not iv:
            continue
        name_iv, days, months = iv
        amounts = [round(per_day[d], 2) for d in dates]
        med = statistics.median(amounts)
        if sum(1 for b in amounts[-6:] if b > med * 2 or b < med / 2) > 1:
            continue  # amounts all over the place: a shop, not a contract (one odd payment is fine)
        last_paid = dates[-1]
        if (today - last_paid).days > 3 * days:
            continue  # ended
        names = [k.t.counterparty for k in ks]
        c = _cfg_for(names, key, cfg) or {}
        if c.get("ignore"):
            continue
        next_due = _add_months(last_paid, months)
        tolerance = 10 if months == 1 else 20
        previous, increased = _price_change(amounts, dates)
        v = Contract(
            name=c.get("name") or Counter(names).most_common(1)[0][0],
            key=key,
            category=max(ks, key=lambda k: k.t.booking_date).category,
            interval=name_iv,
            amount=amounts[-1],
            per_month=amounts[-1] / months,
            per_year=amounts[-1] * 12 / months,
            last_paid=last_paid,
            next_due=next_due,
            count=len(per_day),
            missing=(today - next_due).days > tolerance,
            previous=previous,
            increased_since=increased,
            note=c.get("note", ""),
        )
        if c.get("term_end"):
            v.term_end = date.fromisoformat(str(c["term_end"]))
            if v.term_end >= today:
                v.cancel_by = _add_months(v.term_end, -int(c.get("notice_months", 1)))
                v.days_to_deadline = (v.cancel_by - today).days
        out.append(v)
    return sorted(out, key=lambda v: -v.per_month)

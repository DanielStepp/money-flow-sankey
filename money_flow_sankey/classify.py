"""Decide for every booking: income, expense, saving or internal transfer."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .load import Transaction

# Default hints (German and English bank texts); all overridable in config.toml.
SAVINGS_PATTERN = r"trade ?republic|coinbase|scalable|bitpanda|tagesgeld|festgeld|sparplan|depot|wertpapier|sparkonto"
INTEREST_PATTERN = r"zins|dividende|ausschuettung|ausschüttung|interest|saveback|round ?up"
TRADE_PATTERN = r"kauf|verkauf|sparplan|order|wertpapier|buy|sell|trade|ausführung|ausfuehrung"
DOUBLE_COUNT_HINT = r"kreditkart|credit ?card|paypal|amex|american express|easybank|visa|mastercard|klarna"

INTERNAL = "internal"
SAVING = "savings"
FLOW = "flow"  # income or expense; decided by the net sign of its category


@dataclass
class Account:
    name: str
    kind: str = "spending"  # spending | savings
    iban: str = ""
    match: str = ""  # regex on account name / counterparty text

    def matches_own(self, account: str, account_name: str) -> bool:
        k = account.replace(" ", "").upper()
        if self.iban and k == self.iban:
            return True
        if account_name and account_name.strip().lower() == self.name.lower():
            return True
        if self.match and re.search(self.match, f"{account} {account_name}", re.I):
            return True
        return False


@dataclass
class Rule:
    match: str
    category: str
    subcategory: str = ""
    field: str = "text"  # text | counterparty | counterparty_norm | purpose | counter_iban
    amount: str = ""  # "", "positive", "negative"
    # True: only re-categorise; own-account transfers stay transfers (e.g. a merchant rule
    # must not turn the giro side of a PayPal payment into a second expense)
    keep_transfer: bool = False
    account: str = ""  # optional regex: only bookings on matching own accounts
    since: str = ""  # optional ISO date: rule only applies to bookings on/after this day
    # split: the fixed part (amount, sign of the booking) gets category/subcategory,
    # the remainder goes to `remainder` ("savings" or a category name)
    fixed_amount: float = 0.0
    remainder: str = ""
    remainder_subcategory: str = ""

    def hits(self, t: Transaction) -> bool:
        if self.account and not re.search(self.account, f"{t.account} {t.account_name}", re.I):
            return False
        if self.since and t.booking_date < date.fromisoformat(self.since):
            return False
        return self._hits(t)

    def _hits(self, t: Transaction) -> bool:
        if self.amount == "positive" and t.amount <= 0:
            return False
        if self.amount == "negative" and t.amount >= 0:
            return False
        return re.search(self.match, getattr(t, self.field), re.I) is not None


@dataclass
class Config:
    accounts: list[Account] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)
    own_names: list[str] = field(default_factory=list)
    savings_pattern: str = SAVINGS_PATTERN
    interest_pattern: str = INTEREST_PATTERN
    trade_pattern: str = TRADE_PATTERN
    use_finanzguru_categories: bool = True
    columns: dict[str, str] = field(default_factory=dict)
    bonus: dict = field(default_factory=dict)  # {match, factor, paid_following_year}: split salary payments into salary + bonus
    budget: dict = field(default_factory=dict)  # {savings_target: €/month, categories: {name: €/month}}
    contracts: list[dict] = field(default_factory=list)  # [[contract]]: name, term_end, notice_months, note, ignore
    fiscal_year_start_month: int = 1  # 1 = calendar year, 7 = July-June, ...

    @classmethod
    def load(cls, path: Path | None) -> "Config":
        if path is None or not path.exists():
            return cls()
        d = tomllib.loads(path.read_text(encoding="utf-8"))
        rules = list(d.get("rule", []))
        learned = path.parent / "learned.toml"  # rules learned from Telegram answers, after own rules
        if learned.exists():
            rules += tomllib.loads(learned.read_text(encoding="utf-8")).get("rule", [])
        return cls(
            accounts=[Account(**{**k, "iban": k.get("iban", "").replace(" ", "").upper()}) for k in d.get("account", [])],
            rules=[Rule(**r) for r in rules],
            own_names=d.get("own_names", []),
            savings_pattern=d.get("savings_pattern", SAVINGS_PATTERN),
            interest_pattern=d.get("interest_pattern", INTEREST_PATTERN),
            trade_pattern=d.get("trade_pattern", TRADE_PATTERN),
            use_finanzguru_categories=d.get("use_finanzguru_categories", True),
            columns=d.get("columns", {}),
            bonus=d.get("bonus", {}),
            contracts=list(d.get("contract", [])),
            budget=d.get("budget", {}),
            fiscal_year_start_month=int(d.get("fiscal_year_start_month", 1)),
        )


@dataclass
class Classified:
    t: Transaction
    kind: str  # INTERNAL | SAVING | FLOW
    category: str
    subcategory: str = ""
    reason: str = ""  # why — shown in the review CSV
    hint: str = ""

    @property
    def saving_amount(self) -> float:
        """Positive = money moved into savings, negative = taken out."""
        return -self.t.amount


def _source_kind(t: Transaction, cfg: Config) -> Account | None:
    for k in cfg.accounts:
        if k.matches_own(t.account, t.account_name):
            return k
    return None


def _target_account(t: Transaction, cfg: Config) -> Account | None:
    if t.counter_iban:
        for k in cfg.accounts:
            if k.iban and k.iban == t.counter_iban:
                return k
    for k in cfg.accounts:
        if k.match and re.search(k.match, t.text, re.I):
            return k
    return None


def classify(t: Transaction, cfg: Config) -> Classified:
    src = _source_kind(t, cfg)
    src_kind = src.kind if src else "spending"

    rule = next((r for r in cfg.rules if r.hits(t)), None)
    cat_rule = rule
    if rule and rule.keep_transfer:
        rule = None  # transfer detection below runs as if there were no rule
    if rule:
        cat = rule.category.strip().lower()
        if cat in ("internal", "transfer"):
            return Classified(t, INTERNAL, "Transfer", rule.subcategory, f"rule {rule.match!r}")
        if cat == "savings":
            if src_kind == "savings":
                return Classified(t, INTERNAL, "Transfer", "", "saving rule, counter-booking on a savings account")
            return Classified(t, SAVING, "Savings", rule.subcategory or "Savings", f"rule {rule.match!r}")

    tgt = _target_account(t, cfg)
    to_self = any(n.lower() in t.counterparty.lower() for n in cfg.own_names if n)
    looks_saving = re.search(cfg.savings_pattern, t.text, re.I) is not None
    is_transfer = tgt is not None or t.transfer_flag or to_self

    if not rule and (is_transfer or (looks_saving and src_kind == "spending")):
        tgt_kind = tgt.kind if tgt else ("savings" if looks_saving else "unknown")
        why = ("IBAN/pattern of own account" if tgt else "Finanzguru transfer flag" if t.transfer_flag
               else "transfer to yourself" if to_self else "savings pattern")
        if src_kind == "spending" and tgt_kind == "savings":
            target = tgt.name if tgt else _guess_saving_name(t.text)
            return Classified(t, SAVING, "Savings", target, why)
        if src_kind == "savings" and tgt_kind == "savings":
            return Classified(t, INTERNAL, "Transfer", "savings ↔ savings", why)
        if src_kind == "savings":
            return Classified(t, INTERNAL, "Transfer", "counter-booking on savings account",
                                 why + " (counted on the spending account)")
        hint = "" if tgt else "transfer without a known target account: check whether it is saving"
        return Classified(t, INTERNAL, "Transfer", "spending ↔ spending" if tgt else "unclear", why, hint)

    if not rule and src_kind == "savings":
        if t.amount > 0 and re.search(cfg.interest_pattern, t.text, re.I):
            return Classified(t, FLOW, "Investment income", "Interest/Dividends", "savings account, interest pattern")
        if re.search(cfg.trade_pattern, t.text, re.I) or t.amount > 0:
            return Classified(t, INTERNAL, "Transfer", "Securities trading", "savings account, stays in your assets")

    if cat_rule:
        cat, sub, why = cat_rule.category, cat_rule.subcategory, f"rule {cat_rule.match!r}"
    elif cfg.use_finanzguru_categories and t.category.strip().lower() in ("sparen", "savings"):
        return Classified(t, SAVING, "Savings", _guess_saving_name(t.text), "Finanzguru category Sparen")
    elif cfg.use_finanzguru_categories and t.category:
        cat, sub, why = t.category, t.subcategory, "Finanzguru category"
    else:
        cat, sub, why = "Uncategorized", "", "no rule"
    hint = ""
    if not cat_rule and re.search(DOUBLE_COUNT_HINT, t.text, re.I) and abs(t.amount) >= 100:
        hint = ("Settlement of another account? If that account is in the export too, "
                "add a rule with category 'internal', otherwise it is counted twice")
    return Classified(t, FLOW, cat or "Uncategorized", sub, why, hint)


def _guess_saving_name(text: str) -> str:
    for pat, name in ((r"trade ?republic", "Trade Republic"), (r"coinbase", "Coinbase"),
                      (r"scalable", "Scalable Capital"), (r"bitpanda", "Bitpanda"),
                      (r"tagesgeld", "Call money"), (r"festgeld", "Fixed deposit")):
        if re.search(pat, text, re.I):
            return name
    return "Savings (other)"


PAYPAL_DEBIT = r"pp\.\d+\.pp|paypal|ihr einkauf bei|your purchase at"


def classify_split(t: Transaction, cfg: Config) -> list[Classified]:
    """Like classify(), but a matching rule with `fixed_amount` splits the booking in two:
    the fixed part with the rule's category and the remainder as `remainder` (runs before
    own-account transfer detection, e.g. giro -> side account = club fee + reserve)."""
    from dataclasses import replace as dc_replace
    rule = next((r for r in cfg.rules if r.hits(t)), None)
    if not rule or not rule.fixed_amount:
        return [classify(t, cfg)]
    sign = -1 if t.amount < 0 else 1
    fix = round(sign * min(abs(rule.fixed_amount), abs(t.amount)), 2)
    remainder = round(t.amount - fix, 2)
    why = f"rule {rule.match!r} (split)"
    out = [Classified(dc_replace(t, amount=fix), FLOW, rule.category, rule.subcategory, why)]
    if remainder:
        rt = dc_replace(t, amount=remainder)
        if rule.remainder.strip().lower() == "savings":
            out.append(Classified(rt, SAVING, "Savings", rule.remainder_subcategory or "Savings", why))
        else:
            out.append(Classified(rt, FLOW, rule.remainder or "Uncategorized", rule.remainder_subcategory, why))
    return out


def classify_all(txs: list[Transaction], cfg: Config) -> list[Classified]:
    return _check_paypal_debits([k for t in txs for k in classify_split(t, cfg)], cfg)


def _check_paypal_debits(items: list[Classified], cfg: Config) -> list[Classified]:
    """A PayPal debit on a bank account is a transfer to PayPal; the purchase itself is a
    booking on the PayPal account. If that booking is missing (export gap, split payment),
    the debit is the only trace of the purchase and counts as an expense instead."""
    from dataclasses import replace as dc_replace
    pp = [k for k in cfg.accounts if "paypal" in k.name.lower()]
    if not pp:
        return items

    def on_paypal(t: Transaction) -> bool:
        return any(k.matches_own(t.account, t.account_name) for k in pp)

    pool = [k.t for k in items if k.kind == FLOW and on_paypal(k.t)]
    used: set[int] = set()
    out: list[Classified] = []
    for k in items:
        t = k.t
        if k.kind == INTERNAL and k.subcategory == "unclear" and not on_paypal(t):
            # a booking of the same amount on PayPal within a few days settles it, even without
            # a PayPal marker in the text (e.g. money sent to friends, refunds)
            hit = next((i for i, p in enumerate(pool) if i not in used
                        and abs(p.amount - t.amount) < 0.02 and abs((p.booking_date - t.booking_date).days) <= 5), None)
            if hit is not None:
                used.add(hit)
                k = Classified(t, INTERNAL, "Transfer", "PayPal debit", "counter-booking on the PayPal account")
            elif t.amount < 0 and re.search(PAYPAL_DEBIT, t.text, re.I):
                alt = classify(dc_replace(t, transfer_flag=False), cfg)
                if alt.kind != INTERNAL:
                    k = dc_replace(alt, reason=f"PayPal debit without counter-booking on the PayPal account; {alt.reason}")
        out.append(k)
    return out


def split_bonus(items: list[Classified], cfg: Config) -> list[Classified]:
    """Employers often pay the yearly bonus together with one monthly salary.
    A salary payment (matching cfg.bonus.match) that is more than `factor` times the
    median of the other salary payments in a +-6 month window is split into the
    usual salary and a separate "Bonus" item."""
    if not cfg.bonus.get("match"):
        return items
    import statistics
    from dataclasses import replace as dc_replace
    pat = re.compile(cfg.bonus["match"], re.I)
    factor = float(cfg.bonus.get("factor", 1.3))
    sal = [k for k in items if k.kind == FLOW and k.t.amount > 0 and pat.search(k.t.text)
           and not re.search(r"auslagen|erstattung|spesen", k.t.text, re.I)]
    out: list[Classified] = []
    for k in items:
        if k in sal:
            peers = [o.t.amount for o in sal if o is not k and abs((o.t.booking_date - k.t.booking_date).days) <= 190]
            if len(peers) >= 3:
                normal = statistics.median(peers)
                if k.t.amount > factor * normal:
                    out.append(Classified(dc_replace(k.t, amount=round(normal, 2)), FLOW, "Income",
                                             "Salary", "salary (bonus split off)"))
                    out.append(Classified(dc_replace(k.t, amount=round(k.t.amount - normal, 2)), FLOW,
                                             "Income", "Bonus", f"above {factor}× median salary {normal:.0f} €"))
                    continue
            out.append(Classified(k.t, FLOW, "Income", "Salary", k.reason))
            continue
        out.append(k)
    return out

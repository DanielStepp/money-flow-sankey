"""Combine the Finanzguru history with fetched bank bookings without double counting."""
from __future__ import annotations

from ..classify import Config
from ..load import Transaction


def _account_key(t: Transaction, cfg: Config) -> str:
    for k in cfg.accounts:
        if k.matches_own(t.account, t.account_name):
            return k.name
    return f"?{t.account or t.account_name}"


def merge_history(history: list[Transaction], bank: list[Transaction], cfg: Config) -> list[Transaction]:
    """Per account, the bank source takes over from the last date that account has in the
    history (inclusive): history bookings on/after that day are dropped, bank bookings before it too."""
    cutoff: dict[str, object] = {}
    for t in history:
        k = _account_key(t, cfg)
        if k not in cutoff or t.booking_date > cutoff[k]:
            cutoff[k] = t.booking_date
    bank_accounts = {_account_key(t, cfg) for t in bank}
    out = [t for t in history if not (_account_key(t, cfg) in bank_accounts and t.booking_date >= cutoff[_account_key(t, cfg)])]
    out += [t for t in bank if _account_key(t, cfg) not in cutoff or t.booking_date >= cutoff[_account_key(t, cfg)]]
    out.sort(key=lambda t: t.booking_date)
    return out

from datetime import date

from money_flow_sankey.classify import Config, Account
from money_flow_sankey.load import Transaction
from money_flow_sankey.sync.merge import merge_history

GIRO = "DE02120300000000202051"
CFG = Config(accounts=[Account("Musterbank Giro", "spending", GIRO),
                     Account("PayPal", "spending", "", r"^max\.mustermann@example\.org")])


def t(d, account, name, amount=-1.0, q=""):
    return Transaction(booking_date=d, amount=amount, account=account, account_name=name, source=q)


def test_cutoff_per_account():
    hist = [t(date(2026, 11, 25), GIRO, "Girokonto", q="fg"), t(date(2026, 12, 1), GIRO, "Girokonto", q="fg"),
            t(date(2026, 11, 8), "max.mustermann@example.org", "max.mustermann@example.org", q="fg")]
    bank = [t(date(2026, 11, 20), GIRO, "Musterbank Giro", q="eb"), t(date(2026, 12, 1), GIRO, "Musterbank Giro", q="eb"),
            t(date(2026, 12, 5), GIRO, "Musterbank Giro", q="eb")]
    out = merge_history(hist, bank, CFG)
    assert [(x.booking_date.day, x.source) for x in out] == [(8, "fg"), (25, "fg"), (1, "eb"), (5, "eb")]


def test_accounts_matched_by_config():
    # history names the account "Girokonto", bank data "Musterbank Giro": both are the configured IBAN account
    hist = [t(date(2026, 12, 1), GIRO, "Girokonto", q="fg")]
    bank = [t(date(2026, 12, 1), GIRO, "Musterbank Giro", q="eb")]
    assert [x.source for x in merge_history(hist, bank, CFG)] == ["eb"]


def test_bank_account_without_history_kept_whole():
    bank = [t(date(2026, 1, 1), "DE11", "Neu", q="eb")]
    assert merge_history([], bank, CFG) == bank


def test_build_site_writes_pages(tmp_path):
    from pathlib import Path
    from money_flow_sankey.cli import build_site
    from money_flow_sankey.load import load_all
    root = Path(__file__).resolve().parents[1]
    txs = load_all(sorted((root / "sample").glob("*.csv")))
    n = build_site(txs, Config(), tmp_path / "site")
    assert n >= 2 and (tmp_path / "site" / "index.html").exists()


def test_build_site_uses_given_items(tmp_path):
    from dataclasses import replace
    from pathlib import Path
    from money_flow_sankey.classify import classify_all
    from money_flow_sankey.cli import build_site
    from money_flow_sankey.load import load_all
    root = Path(__file__).resolve().parents[1]
    txs = load_all(sorted((root / "sample").glob("*.csv")))
    items = [replace(k, category="Testkategorie") if k.kind == "flow" and k.t.amount < 0 else k
             for k in classify_all(txs, Config())]
    build_site(txs, Config(), tmp_path / "s", items=items)
    assert "Testkategorie" in (tmp_path / "s" / "index.html").read_text()

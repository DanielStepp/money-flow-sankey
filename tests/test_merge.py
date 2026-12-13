from datetime import date

from finanz_sankey.classify import Config, Konto
from finanz_sankey.load import Transaction
from finanz_sankey.sync.merge import merge_history

GIRO = "DE02120300000000202051"
CFG = Config(konten=[Konto("Musterbank Giro", "konsum", GIRO),
                     Konto("PayPal", "konsum", "", r"^max\.mustermann@example\.org")])


def t(d, konto, name, betrag=-1.0, q=""):
    return Transaction(datum=d, betrag=betrag, konto=konto, konto_name=name, quelle=q)


def test_cutoff_per_account():
    hist = [t(date(2026, 11, 25), GIRO, "Girokonto", q="fg"), t(date(2026, 12, 1), GIRO, "Girokonto", q="fg"),
            t(date(2026, 11, 8), "max.mustermann@example.org", "max.mustermann@example.org", q="fg")]
    bank = [t(date(2026, 11, 20), GIRO, "Musterbank Giro", q="eb"), t(date(2026, 12, 1), GIRO, "Musterbank Giro", q="eb"),
            t(date(2026, 12, 5), GIRO, "Musterbank Giro", q="eb")]
    out = merge_history(hist, bank, CFG)
    assert [(x.datum.day, x.quelle) for x in out] == [(8, "fg"), (25, "fg"), (1, "eb"), (5, "eb")]


def test_accounts_matched_by_config():
    # history names the account "Girokonto", bank data "Musterbank Giro": both are the configured IBAN account
    hist = [t(date(2026, 12, 1), GIRO, "Girokonto", q="fg")]
    bank = [t(date(2026, 12, 1), GIRO, "Musterbank Giro", q="eb")]
    assert [x.quelle for x in merge_history(hist, bank, CFG)] == ["eb"]


def test_bank_account_without_history_kept_whole():
    bank = [t(date(2026, 1, 1), "DE11", "Neu", q="eb")]
    assert merge_history([], bank, CFG) == bank


def test_build_site_writes_pages(tmp_path):
    from pathlib import Path
    from finanz_sankey.cli import build_site
    from finanz_sankey.load import load_all
    root = Path(__file__).resolve().parents[1]
    txs = load_all(sorted((root / "sample").glob("*.csv")))
    n = build_site(txs, Config(), tmp_path / "site")
    assert n >= 2 and (tmp_path / "site" / "index.html").exists()


def test_build_site_uses_given_items(tmp_path):
    from dataclasses import replace
    from pathlib import Path
    from finanz_sankey.classify import classify_all
    from finanz_sankey.cli import build_site
    from finanz_sankey.load import load_all
    root = Path(__file__).resolve().parents[1]
    txs = load_all(sorted((root / "sample").glob("*.csv")))
    items = [replace(k, kategorie="Testkategorie") if k.art == "bewegung" and k.t.betrag < 0 else k
             for k in classify_all(txs, Config())]
    build_site(txs, Config(), tmp_path / "s", items=items)
    assert "Testkategorie" in (tmp_path / "s" / "index.html").read_text()

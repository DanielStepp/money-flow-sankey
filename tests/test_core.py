from datetime import date
from pathlib import Path

import pytest

from finanz_sankey.classify import BEWEGUNG, INTERN, SPAREN, Config, Konto, Regel, classify, classify_all
from finanz_sankey.load import Transaction, detect_columns, load_all, parse_amount, parse_date
from finanz_sankey.report import HUB, build

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("raw,val", [
    ("1.234,56", 1234.56), ("-12,30", -12.3), ("1234.56", 1234.56), ("1,234.56", 1234.56),
    ("1.234", 1234.0), ("12,5 €", 12.5), ("100,00-", -100.0), ("+3,00", 3.0),
])
def test_parse_amount(raw, val):
    assert parse_amount(raw) == pytest.approx(val)


def test_parse_date():
    assert parse_date("03.11.2026") == date(2026, 11, 3)
    assert parse_date("2026-11-03") == date(2026, 11, 3)
    assert parse_date("03.11.26") == date(2026, 11, 3)


def test_detect_columns_umlauts_and_override():
    m = detect_columns(["Buchungstag", "Begünstigter/Auftraggeber", "Betrag", "Analyse-Hauptkategorie"])
    assert m["gegenpartei"] == "Begünstigter/Auftraggeber"
    assert m["kategorie"] == "Analyse-Hauptkategorie"
    with pytest.raises(ValueError):
        detect_columns(["Foo", "Bar"])
    assert detect_columns(["Foo", "Bar"], {"datum": "Foo", "betrag": "Bar"})["betrag"] == "Bar"


def tx(betrag, **kw):
    return Transaction(datum=kw.pop("datum", date(2026, 1, 15)), betrag=betrag, **kw)


CFG = Config(
    konten=[Konto("Giro", "konsum", "DE01"), Konto("Zweit", "konsum", "DE02"),
            Konto("Trade Republic", "spar", "DE03", "trade ?republic")],
    eigene_namen=["Max Muster"],
)


def test_transfer_giro_to_savings_is_saving():
    k = classify(tx(-500, konto="DE01", gegen_iban="DE03", gegenpartei="Max Muster"), CFG)
    assert (k.art, k.unterkategorie, k.spar_betrag) == (SPAREN, "Trade Republic", 500)


def test_incoming_side_on_savings_account_is_ignored():
    assert classify(tx(500, konto="DE03", gegen_iban="DE01"), CFG).art == INTERN


def test_withdrawal_from_savings_is_negative_saving():
    k = classify(tx(300, konto="DE01", gegen_iban="DE03"), CFG)
    assert k.art == SPAREN and k.spar_betrag == -300


def test_giro_to_giro_is_internal():
    assert classify(tx(-200, konto="DE01", gegen_iban="DE02"), CFG).art == INTERN


def test_unknown_own_transfer_is_flagged():
    k = classify(tx(-200, konto="DE01", umbuchung=True, gegenpartei="Bank X"), CFG)
    assert k.art == INTERN and k.hinweis


def test_spar_pattern_without_flag():
    k = classify(tx(-50, konto="DE01", gegenpartei="Coinbase Germany"), Config())
    assert k.art == SPAREN and k.unterkategorie == "Coinbase"


def test_savings_account_interest_and_trades():
    assert classify(tx(4.1, konto="DE03", zweck="Zinszahlung"), CFG).art == BEWEGUNG
    assert classify(tx(-500, konto="DE03", zweck="Sparplan Ausführung"), CFG).art == INTERN
    assert classify(tx(-20, konto="DE03", gegenpartei="REWE", zweck="Kartenzahlung"), CFG).art == BEWEGUNG


def test_rule_beats_finanzguru_and_special_rules():
    cfg = Config(regeln=[Regel("rewe", "Essen", "Markt"), Regel("kreditkartenabrechnung", "intern"),
                         Regel("onvista", "sparen", "Onvista")])
    assert classify(tx(-10, gegenpartei="REWE", kategorie="Shopping"), cfg).kategorie == "Essen"
    assert classify(tx(-900, zweck="Kreditkartenabrechnung"), cfg).art == INTERN
    k = classify(tx(-100, gegenpartei="onvista bank"), cfg)
    assert (k.art, k.unterkategorie) == (SPAREN, "Onvista")


def test_rule_can_keep_transfers():
    cfg = Config(konten=CFG.konten, regeln=[Regel("g2a", "Freizeit", "Gaming PC", "gegenpartei",
                                                   umbuchung_behalten=True)])
    giro_side = classify(tx(-10, gegenpartei="G2A", umbuchung=True), cfg)
    assert giro_side.art == INTERN
    paypal_side = classify(tx(-10, gegenpartei="G2A", kategorie="Sonstiges"), cfg)
    assert (paypal_side.kategorie, paypal_side.unterkategorie) == ("Freizeit", "Gaming PC")


def test_rule_konto_filter():
    cfg = Config(regeln=[Regel("^$", "Wohnen", feld="zweck", konto="giro")])
    assert classify(tx(5, konto_name="Girokonto"), cfg).kategorie == "Wohnen"
    assert classify(tx(5, konto_name="PayPal", kategorie="X"), cfg).kategorie == "X"


def test_paypal_debit_counts_only_without_paypal_booking():
    cfg = Config(konten=CFG.konten + [Konto("PayPal", "konsum", match="^me@example")])
    pp_zweck = "1234/PP.6844.PP/. Bahn, Ihr Einkauf"
    items = classify_all([
        tx(-20, gegenpartei="Bahn", zweck=pp_zweck, umbuchung=True, kategorie="Mobilitaet", konto="DE01"),
        tx(-20, gegenpartei="Bahn", kategorie="Mobilitaet", konto="me@example.com", datum=date(2026, 1, 13)),
        tx(-35, gegenpartei="eBay", zweck=pp_zweck, umbuchung=True, kategorie="Lifestyle", konto="DE01"),
    ], cfg)
    assert [(k.art, k.kategorie) for k in items] == [(INTERN, "Umbuchung"), (BEWEGUNG, "Mobilitaet"),
                                                       (BEWEGUNG, "Lifestyle")]
    assert not items[0].hinweis


def test_finanzguru_category_and_fallback():
    assert classify(tx(-10, kategorie="Wohnen", unterkategorie="Miete"), Config()).kategorie == "Wohnen"
    assert classify(tx(-10), Config()).kategorie == "Unkategorisiert"
    assert classify(tx(-10, kategorie="Wohnen"), Config(finanzguru_kategorien=False)).kategorie == "Unkategorisiert"


def _balanced(a):
    inflow = sum(f.value for f in a.flows if f.target == HUB)
    outflow = sum(f.value for f in a.flows if f.source == HUB)
    return inflow, outflow


def test_build_balances_and_refunds_net_out():
    items = classify_all([
        tx(3000, kategorie="Einnahmen", unterkategorie="Gehalt"),
        tx(-1000, kategorie="Wohnen", unterkategorie="Miete"),
        tx(-100, kategorie="Shopping", unterkategorie="Online"),
        tx(40, kategorie="Shopping", unterkategorie="Online"),  # refund
        tx(-500, konto="DE01", gegen_iban="DE03"),
        tx(-4000, kategorie="Reisen", datum=date(2026, 2, 1)),
    ], CFG)
    a = build(items)
    inflow, outflow = _balanced(a)
    assert inflow == pytest.approx(outflow)
    assert a.einnahmen == 3000 and a.ausgaben == pytest.approx(5060) and a.sparen == 500
    assert a.rest == pytest.approx(-2560)
    assert a.monate == 2
    assert build(items, pro_monat=True).einnahmen == 1500


def test_sample_export_end_to_end(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "sample"))
    import generate
    p = tmp_path / "ex.csv"
    generate.main(str(p))
    txs = load_all([p, p])  # same file twice must not double
    assert len(txs) == len(load_all([p]))
    cfg = Config(konten=[Konto("Girokonto", "konsum", "DE11000000000000000001"),
                         Konto("Zweitkonto", "konsum", "DE11000000000000000002"),
                         Konto("Trade Republic", "spar", "DE11000000000000000003")])
    a = build(classify_all(txs, cfg))
    assert a.sparen == pytest.approx(12 * 500)
    assert a.einnahmen == pytest.approx(12 * 3150 + 1200 + 12 * 4.10)
    inflow, outflow = _balanced(a)
    assert inflow == pytest.approx(outflow)
    from finanz_sankey.render import page
    html = page(a)
    assert "Trade Republic" in html and "plotly" in html.lower()


def test_finanzguru_sparen_category_counts_as_saving():
    k = classify(tx(-100, kategorie="Sparen", unterkategorie="Kapitalanlage", gegenpartei="coinbase"), Config())
    assert (k.art, k.unterkategorie) == (SPAREN, "Coinbase")


def test_bonus_is_split_from_salary():
    from finanz_sankey.classify import split_bonus
    cfg = Config(bonus={"match": "acme", "faktor": 1.3})
    txs = [tx(4000, datum=date(2026, m, 24), gegenpartei="ACME GmbH", kategorie="Einnahmen",
              unterkategorie="Lohn / Gehalt") for m in range(1, 13)]
    txs[9] = tx(10000, datum=date(2026, 10, 24), gegenpartei="ACME GmbH", kategorie="Einnahmen")
    txs.append(tx(50, gegenpartei="ACME GmbH", zweck="Auslagenerstattung 12", kategorie="Einnahmen"))
    items = split_bonus(classify_all(txs, cfg), cfg)
    bonus = [k for k in items if k.unterkategorie == "Bonus"]
    assert len(bonus) == 1 and bonus[0].t.betrag == 6000
    assert sum(k.t.betrag for k in items if k.unterkategorie == "Gehalt") == 12 * 4000
    assert sum(k.t.betrag for k in items) == 12 * 4000 + 6000 + 50


def test_bonus_kpis():
    items = classify_all([tx(4000, kategorie="Einnahmen", unterkategorie="Gehalt"),
                          tx(6000, kategorie="Einnahmen", unterkategorie="Bonus"),
                          tx(-2000, kategorie="Wohnen"),
                          tx(-7000, konto="DE01", gegen_iban="DE03")], CFG)
    a = build(items)
    assert a.bonus == 6000 and a.planbar == 4000
    assert build(items, tiefe=1).bonus == 6000
    assert a.sparquote_ohne_bonus == pytest.approx((7000 + 1000 - 6000) / 4000)


def test_earned_bonus_belongs_to_previous_fiscal_year():
    from finanz_sankey.report import earned_bonus
    items = classify_all([tx(6000, datum=date(2026, 10, 23), kategorie="Einnahmen", unterkategorie="Bonus")], Config())
    assert earned_bonus(items, 2025) == (6000, "ausgezahlt 10/2026")
    assert earned_bonus(items, 2026)[0] is None


def test_soll_plan_balances():
    from finanz_sankey.report import soll
    a = build(classify_all([tx(3500, kategorie="Einnahmen", unterkategorie="Gehalt"), tx(-2000, kategorie="Wohnen")], Config()))
    flows, labels, info = soll(a, {"netto": 3500, "sparziel": 1500, "puffer": 100,
                                   "kategorien": {"Wohnen": 1100, "Essen": 800}})
    inflow = sum(f.value for f in flows if f.target == HUB)
    outflow = sum(f.value for f in flows if f.source == HUB)
    assert inflow == pytest.approx(outflow) and info["frei"] == 0
    flows, labels, info = soll(a, {"netto": 3500, "sparziel": 2350, "kategorien": {"Wohnen": 2100}})
    assert info["frei"] == -950 and "luecke" in labels

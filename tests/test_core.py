from datetime import date
from pathlib import Path

import pytest

from money_flow_sankey.classify import FLOW, INTERNAL, SAVING, Config, Account, Rule, classify, classify_all
from money_flow_sankey.load import Transaction, detect_columns, load_all, parse_amount, parse_date
from money_flow_sankey.report import HUB, build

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
    assert m["counterparty"] == "Begünstigter/Auftraggeber"
    assert m["category"] == "Analyse-Hauptkategorie"
    with pytest.raises(ValueError):
        detect_columns(["Foo", "Bar"])
    assert detect_columns(["Foo", "Bar"], {"booking_date": "Foo", "amount": "Bar"})["amount"] == "Bar"


def tx(amount, **kw):
    return Transaction(booking_date=kw.pop("booking_date", date(2026, 1, 15)), amount=amount, **kw)


CFG = Config(
    accounts=[Account("Giro", "spending", "DE01"), Account("Zweit", "spending", "DE02"),
            Account("Trade Republic", "savings", "DE03", "trade ?republic")],
    own_names=["Max Muster"],
)


def test_transfer_giro_to_savings_is_saving():
    k = classify(tx(-500, account="DE01", counter_iban="DE03", counterparty="Max Muster"), CFG)
    assert (k.kind, k.subcategory, k.saving_amount) == (SAVING, "Trade Republic", 500)


def test_incoming_side_on_savings_account_is_ignored():
    assert classify(tx(500, account="DE03", counter_iban="DE01"), CFG).kind == INTERNAL


def test_withdrawal_from_savings_is_negative_saving():
    k = classify(tx(300, account="DE01", counter_iban="DE03"), CFG)
    assert k.kind == SAVING and k.saving_amount == -300


def test_giro_to_giro_is_internal():
    assert classify(tx(-200, account="DE01", counter_iban="DE02"), CFG).kind == INTERNAL


def test_unknown_own_transfer_is_flagged():
    k = classify(tx(-200, account="DE01", transfer_flag=True, counterparty="Bank X"), CFG)
    assert k.kind == INTERNAL and k.hint


def test_savings_pattern_without_flag():
    k = classify(tx(-50, account="DE01", counterparty="Coinbase Germany"), Config())
    assert k.kind == SAVING and k.subcategory == "Coinbase"


def test_savings_account_interest_and_trades():
    assert classify(tx(4.1, account="DE03", purpose="Zinszahlung"), CFG).kind == FLOW
    assert classify(tx(-500, account="DE03", purpose="Sparplan Ausführung"), CFG).kind == INTERNAL
    assert classify(tx(-20, account="DE03", counterparty="REWE", purpose="Kartenzahlung"), CFG).kind == FLOW


def test_rule_beats_finanzguru_and_special_rules():
    cfg = Config(rules=[Rule("rewe", "Food", "Markt"), Rule("kreditkartenabrechnung", "internal"),
                         Rule("onvista", "savings", "Onvista")])
    assert classify(tx(-10, counterparty="REWE", category="Shopping"), cfg).category == "Food"
    assert classify(tx(-900, purpose="Kreditkartenabrechnung"), cfg).kind == INTERNAL
    k = classify(tx(-100, counterparty="onvista bank"), cfg)
    assert (k.kind, k.subcategory) == (SAVING, "Onvista")


def test_rule_can_keep_transfers():
    cfg = Config(accounts=CFG.accounts, rules=[Rule("g2a", "Leisure", "Gaming PC", "counterparty",
                                                   keep_transfer=True)])
    giro_side = classify(tx(-10, counterparty="G2A", transfer_flag=True), cfg)
    assert giro_side.kind == INTERNAL
    paypal_side = classify(tx(-10, counterparty="G2A", category="Sonstiges"), cfg)
    assert (paypal_side.category, paypal_side.subcategory) == ("Leisure", "Gaming PC")


def test_rule_account_filter():
    cfg = Config(rules=[Rule("^$", "Housing", field="purpose", account="giro")])
    assert classify(tx(5, account_name="Girokonto"), cfg).category == "Housing"
    assert classify(tx(5, account_name="PayPal", category="X"), cfg).category == "X"


def test_paypal_debit_counts_only_without_paypal_booking():
    cfg = Config(accounts=CFG.accounts + [Account("PayPal", "spending", match="^me@example")])
    pp_zweck = "1234/PP.6844.PP/. Bahn, Ihr Einkauf"
    items = classify_all([
        tx(-20, counterparty="Bahn", purpose=pp_zweck, transfer_flag=True, category="Mobilitaet", account="DE01"),
        tx(-20, counterparty="Bahn", category="Mobilitaet", account="me@example.com", booking_date=date(2026, 1, 13)),
        tx(-35, counterparty="eBay", purpose=pp_zweck, transfer_flag=True, category="Lifestyle", account="DE01"),
    ], cfg)
    assert [(k.kind, k.category) for k in items] == [(INTERNAL, "Transfer"), (FLOW, "Mobilitaet"),
                                                       (FLOW, "Lifestyle")]
    assert not items[0].hint


def test_finanzguru_category_and_fallback():
    assert classify(tx(-10, category="Housing", subcategory="Rent"), Config()).category == "Housing"
    assert classify(tx(-10), Config()).category == "Uncategorized"
    assert classify(tx(-10, category="Housing"), Config(use_finanzguru_categories=False)).category == "Uncategorized"


def _balanced(a):
    inflow = sum(f.value for f in a.flows if f.target == HUB)
    outflow = sum(f.value for f in a.flows if f.source == HUB)
    return inflow, outflow


def test_build_balances_and_refunds_net_out():
    items = classify_all([
        tx(3000, category="Income", subcategory="Salary"),
        tx(-1000, category="Housing", subcategory="Rent"),
        tx(-100, category="Shopping", subcategory="Online"),
        tx(40, category="Shopping", subcategory="Online"),  # refund
        tx(-500, account="DE01", counter_iban="DE03"),
        tx(-4000, category="Travel", booking_date=date(2026, 2, 1)),
    ], CFG)
    a = build(items)
    inflow, outflow = _balanced(a)
    assert inflow == pytest.approx(outflow)
    assert a.income == 3000 and a.expenses == pytest.approx(5060) and a.savings == 500
    assert a.remainder == pytest.approx(-2560)
    assert a.months == 2
    assert build(items, per_month=True).income == 1500


def test_sample_export_end_to_end(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "sample"))
    import generate
    p = tmp_path / "ex.csv"
    generate.main(str(p))
    txs = load_all([p, p])  # same file twice must not double
    assert len(txs) == len(load_all([p]))
    cfg = Config(accounts=[Account("Girokonto", "spending", "DE11000000000000000001"),
                         Account("Zweitkonto", "spending", "DE11000000000000000002"),
                         Account("Trade Republic", "savings", "DE11000000000000000003")])
    a = build(classify_all(txs, cfg))
    assert a.savings == pytest.approx(12 * 500)
    assert a.income == pytest.approx(12 * 3150 + 1200 + 12 * 4.10)
    inflow, outflow = _balanced(a)
    assert inflow == pytest.approx(outflow)
    from money_flow_sankey.render import page
    html = page(a)
    assert "Trade Republic" in html and "plotly" in html.lower()


def test_finanzguru_sparen_category_counts_as_saving():
    k = classify(tx(-100, category="Savings", subcategory="Kapitalanlage", counterparty="coinbase"), Config())
    assert (k.kind, k.subcategory) == (SAVING, "Coinbase")


def test_bonus_is_split_from_salary():
    from money_flow_sankey.classify import split_bonus
    cfg = Config(bonus={"match": "acme", "factor": 1.3})
    txs = [tx(4000, booking_date=date(2026, m, 24), counterparty="ACME GmbH", category="Income",
              subcategory="Lohn / Gehalt") for m in range(1, 13)]
    txs[9] = tx(10000, booking_date=date(2026, 10, 24), counterparty="ACME GmbH", category="Income")
    txs.append(tx(50, counterparty="ACME GmbH", purpose="Auslagenerstattung 12", category="Income"))
    items = split_bonus(classify_all(txs, cfg), cfg)
    bonus = [k for k in items if k.subcategory == "Bonus"]
    assert len(bonus) == 1 and bonus[0].t.amount == 6000
    assert sum(k.t.amount for k in items if k.subcategory == "Salary") == 12 * 4000
    assert sum(k.t.amount for k in items) == 12 * 4000 + 6000 + 50


def test_bonus_kpis():
    items = classify_all([tx(4000, category="Income", subcategory="Salary"),
                          tx(6000, category="Income", subcategory="Bonus"),
                          tx(-2000, category="Housing"),
                          tx(-7000, account="DE01", counter_iban="DE03")], CFG)
    a = build(items)
    assert a.bonus == 6000 and a.plannable == 4000
    assert build(items, depth=1).bonus == 6000
    assert a.savings_rate_excl_bonus == pytest.approx((7000 + 1000 - 6000) / 4000)


def test_earned_bonus_belongs_to_previous_fiscal_year():
    from money_flow_sankey.report import earned_bonus
    items = classify_all([tx(6000, booking_date=date(2026, 10, 23), category="Income", subcategory="Bonus")], Config())
    assert earned_bonus(items, 2025) == (6000, "paid 2026-10")
    assert earned_bonus(items, 2026)[0] is None


def test_soll_plan_balances():
    from money_flow_sankey.report import plan
    a = build(classify_all([tx(3500, category="Income", subcategory="Salary"), tx(-2000, category="Housing")], Config()))
    flows, labels, info = plan(a, {"net": 3500, "savings_target": 1500, "buffer": 100,
                                   "categories": {"Housing": 1100, "Food": 800}})
    inflow = sum(f.value for f in flows if f.target == HUB)
    outflow = sum(f.value for f in flows if f.source == HUB)
    assert inflow == pytest.approx(outflow) and info["unplanned"] == 0
    flows, labels, info = plan(a, {"net": 3500, "savings_target": 2350, "categories": {"Housing": 2100}})
    assert info["unplanned"] == -950 and "gap" in labels

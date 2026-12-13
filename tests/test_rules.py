from datetime import date

from money_flow_sankey.classify import FLOW, INTERNAL, SAVING, Config, Account, Rule, classify_all
from money_flow_sankey.load import Transaction

GIRO = "DE02120300000000202051"
SIDE = "DE89370400440532013000"
TR = "DE75512108001245126199"

CFG_SPLIT = Config(
    accounts=[Account("Musterbank Giro", "spending", GIRO), Account("Zweitbank Konto", "spending", SIDE),
            Account("Trade Republic clearing account", "spending", TR)],
    rules=[
        Rule(match=SIDE, field="counter_iban", since="2026-12-03", category="Leisure", subcategory="Sport",
              fixed_amount=19.90, remainder="savings", remainder_subcategory="Club reserve"),
        Rule(match="freibad|hallenbad", field="counterparty", since="2026-12-03",
              category="savings", subcategory="Club reserve"),
        Rule(match="^kiosk", field="counterparty", since="2026-12-03", category="Food & drinks"),
    ],
    own_names=["Max Mustermann"],
)


def tx(amount, booking_date, **kw):
    return Transaction(booking_date=booking_date, amount=amount, **kw)


def test_ab_limits_rule():
    before = tx(-4.0, date(2026, 12, 2), account=GIRO, counterparty="Kiosk Nord")
    on = tx(-4.0, date(2026, 12, 3), account=GIRO, counterparty="Kiosk Nord")
    a, b = classify_all([before, on], CFG_SPLIT)
    assert a.category != "Food & drinks"
    assert b.category == "Food & drinks"


def test_split_rule_side_account():
    items = classify_all([tx(-100.0, date(2026, 12, 27), counter_iban=SIDE, account=GIRO,
                             counterparty="Max Mustermann", purpose="Transfer to own account")], CFG_SPLIT)
    assert [(k.kind, k.category, k.subcategory, round(k.t.amount, 2)) for k in items] == [
        (FLOW, "Leisure", "Sport", -19.90), (SAVING, "Savings", "Club reserve", -80.10)]


def test_split_rule_not_before_ab():
    items = classify_all([tx(-100.0, date(2026, 11, 27), counter_iban=SIDE, account=GIRO,
                             counterparty="Max Mustermann", purpose="Transfer to own account")], CFG_SPLIT)
    assert len(items) == 1 and items[0].kind == INTERNAL


def test_pool_rule_counts_as_saving():
    [k] = classify_all([tx(-3.5, date(2027, 6, 20), account=TR, counterparty="Freibad")], CFG_SPLIT)
    assert (k.kind, k.subcategory, k.saving_amount) == (SAVING, "Club reserve", 3.5)

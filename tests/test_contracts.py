from datetime import date, timedelta

from money_flow_sankey.classify import FLOW, INTERNAL, SAVING, Config, Classified
from money_flow_sankey.load import Transaction
from money_flow_sankey.contracts import detect

TODAY = date(2026, 12, 13)


def k(d, amount, party, cat="Subscriptions", kind=FLOW):
    return Classified(Transaction(booking_date=d, amount=amount, counterparty=party), kind, cat)


def monthly(party, amounts, start=date(2026, 1, 3), cat="Subscriptions"):
    out, d = [], start
    for b in amounts:
        out.append(k(d, -b, party, cat))
        d = date(d.year + (d.month == 12), d.month % 12 + 1, d.day)
    return out


def by_name(vs):
    return {v.name: v for v in vs}


def test_monthly_contract_detected():
    vs = detect(monthly("Netflix", [6.0] * 12), TODAY)
    v = by_name(vs)["Netflix"]
    assert v.interval == "monthly" and v.amount == 6.0 and round(v.per_month, 2) == 6.0
    assert round(v.per_year, 2) == 72.0 and v.last_paid == date(2026, 12, 3) and v.next_due == date(2027, 1, 3)


def test_irregular_shop_not_a_contract():
    items = [k(TODAY - timedelta(days=d), -20 - d % 7, "REWE") for d in (2, 5, 9, 16, 17, 30, 44, 51, 70, 71)]
    assert detect(items, TODAY) == []


def test_yearly_contract_detected():
    items = [k(date(y, 3, 1), -48.23, "getsafe") for y in (2024, 2025, 2026)]
    v = by_name(detect(items, TODAY))["getsafe"]
    assert v.interval == "yearly" and round(v.per_month, 2) == 4.02 and v.next_due == date(2027, 3, 1)


def test_price_increase_flagged():
    v = by_name(detect(monthly("Netflix", [4.0] * 9 + [6.0] * 3), TODAY))["Netflix"]
    assert v.previous == 4.0 and v.amount == 6.0 and v.increased_since == date(2026, 10, 3)


def test_no_increase_for_stable_price():
    v = by_name(detect(monthly("Rent", [1175.0] * 12), TODAY))["Rent"]
    assert v.increased_since is None and v.previous is None


def test_ended_contract_dropped():
    assert detect(monthly("McFIT", [24.9] * 6, start=date(2025, 1, 5)), TODAY) == []


def test_missing_payment_marked():
    v = by_name(detect(monthly("Strom", [40.89] * 10), TODAY))["Strom"]  # last 2026-10-03
    assert v.missing


def test_transfers_and_savings_ignored():
    items = monthly("Ich selbst", [500.0] * 12)
    items = [k(x.t.booking_date, x.t.amount, x.t.counterparty, kind=INTERNAL) for x in items]
    items += [k(x.t.booking_date, x.t.amount, "MSCI World", kind=SAVING) for x in monthly("x", [50.0] * 12)]
    assert detect(items, TODAY) == []


def test_name_change_after_bank_switch_merged():
    items = monthly("Netzanbieter", [39.99] * 11) + [k(date(2026, 12, 3), -39.99, "NETZANBIETER GMBH")]
    vs = detect(items, TODAY)
    assert len(vs) == 1 and vs[0].count == 12 and not vs[0].missing


def test_config_adds_deadline_and_name():
    cfg = [{"match": "netzanbieter", "name": "Internet Zuhause", "term_end": "2027-04-15",
            "notice_months": 1, "note": "Tarif 100 Mbit"}]
    v = detect(monthly("NETZANBIETER GMBH", [39.99] * 12), TODAY, cfg)[0]
    assert v.name == "Internet Zuhause" and v.cancel_by == date(2027, 3, 15) and v.note == "Tarif 100 Mbit"
    assert v.days_to_deadline == (date(2027, 3, 15) - TODAY).days


def test_config_can_hide_false_positive():
    cfg = [{"match": "^netflix$", "ignore": True}]
    assert detect(monthly("Netflix", [6.0] * 12), TODAY, cfg) == []


def test_split_booking_counts_once_per_date():
    # ZWEIT split rule: one bank booking becomes two items (Verein + reserve) with the same counterparty
    items = monthly("Zweitbank", [19.9] * 12, cat="Leisure") + monthly("Zweitbank", [80.1] * 12, cat="Reserve")
    items = [x for x in items if x.category == "Leisure"] + \
            [Classified(x.t, SAVING, "savings") for x in items if x.category == "Reserve"]
    v = detect(items, TODAY)[0]
    assert v.amount == 19.9


def test_config_toml_loads_contracts(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[[contract]]\nmatch = "netzanbieter"\nterm_end = "2027-04-15"\n', encoding="utf-8")
    assert Config.load(p).contracts == [{"match": "netzanbieter", "term_end": "2027-04-15"}]


def test_contracts_page_shows_contracts_and_deadline():
    from money_flow_sankey.render import contracts_page
    cfg = [{"match": "netzanbieter", "term_end": "2027-01-20", "notice_months": 1}]
    vs = detect(monthly("Netzanbieter", [39.99] * 12) + monthly("Netflix", [4.0] * 9 + [6.0] * 3), TODAY, cfg)
    html = contracts_page(vs, TODAY)
    assert "Netzanbieter" in html and "Netflix" in html
    assert "45.99" in html  # fixed costs per month
    assert "2026-12-20" in html  # cancel-by date (7 days away) is shown
    assert "4.00" in html and "6.00" in html  # old and new price


def test_index_kpi_fixed_costs():
    from money_flow_sankey.render import fixed_costs_kpi
    vs = detect(monthly("Netzanbieter", [39.99] * 12), TODAY)
    label, value, _ = fixed_costs_kpi(vs)
    assert "Fixed costs" in label and "39.99" in value


def test_one_off_amount_is_not_a_price_change():
    v = by_name(detect(monthly("Netzanbieter", [39.99] * 10 + [10.86, 39.99]), TODAY))["Netzanbieter"]
    assert v.previous is None and v.increased_since is None


def test_price_decrease_keeps_old_price_without_alert():
    v = by_name(detect(monthly("Strom", [59.69] * 8 + [40.89] * 4), TODAY))["Strom"]
    assert v.previous == 59.69 and v.increased_since is None


def test_config_match_joins_different_spellings():
    items = monthly("Lebensversicherung von 1871 a.G.", [50.21] * 11) + [k(date(2026, 12, 3), -50.21, "LEBENSVERS.VON 1871")]
    v = detect(items, TODAY, [{"match": "1871", "name": "BU LV 1871"}])
    assert len(v) == 1 and v[0].name == "BU LV 1871" and v[0].count == 12 and not v[0].missing

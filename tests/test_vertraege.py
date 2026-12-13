from datetime import date, timedelta

from finanz_sankey.classify import BEWEGUNG, INTERN, SPAREN, Config, Klassifiziert
from finanz_sankey.load import Transaction
from finanz_sankey.vertraege import erkennen

HEUTE = date(2026, 12, 13)


def k(d, betrag, party, kat="Abos", art=BEWEGUNG):
    return Klassifiziert(Transaction(datum=d, betrag=betrag, gegenpartei=party), art, kat)


def monthly(party, betraege, start=date(2026, 1, 3), kat="Abos"):
    out, d = [], start
    for b in betraege:
        out.append(k(d, -b, party, kat))
        d = date(d.year + (d.month == 12), d.month % 12 + 1, d.day)
    return out


def by_name(vs):
    return {v.name: v for v in vs}


def test_monthly_contract_detected():
    vs = erkennen(monthly("Netflix", [6.0] * 12), HEUTE)
    v = by_name(vs)["Netflix"]
    assert v.intervall == "monatlich" and v.betrag == 6.0 and round(v.pro_monat, 2) == 6.0
    assert round(v.pro_jahr, 2) == 72.0 and v.letztes == date(2026, 12, 3) and v.naechstes == date(2027, 1, 3)


def test_irregular_shop_not_a_contract():
    items = [k(HEUTE - timedelta(days=d), -20 - d % 7, "REWE") for d in (2, 5, 9, 16, 17, 30, 44, 51, 70, 71)]
    assert erkennen(items, HEUTE) == []


def test_yearly_contract_detected():
    items = [k(date(y, 3, 1), -48.23, "getsafe") for y in (2024, 2025, 2026)]
    v = by_name(erkennen(items, HEUTE))["getsafe"]
    assert v.intervall == "jährlich" and round(v.pro_monat, 2) == 4.02 and v.naechstes == date(2027, 3, 1)


def test_price_increase_flagged():
    v = by_name(erkennen(monthly("Netflix", [4.0] * 9 + [6.0] * 3), HEUTE))["Netflix"]
    assert v.vorher == 4.0 and v.betrag == 6.0 and v.erhoeht_seit == date(2026, 10, 3)


def test_no_increase_for_stable_price():
    v = by_name(erkennen(monthly("Miete", [1175.0] * 12), HEUTE))["Miete"]
    assert v.erhoeht_seit is None and v.vorher is None


def test_ended_contract_dropped():
    assert erkennen(monthly("McFIT", [24.9] * 6, start=date(2025, 1, 5)), HEUTE) == []


def test_missing_payment_marked():
    v = by_name(erkennen(monthly("Strom", [40.89] * 10), HEUTE))["Strom"]  # last 2026-10-03
    assert v.fehlt


def test_transfers_and_savings_ignored():
    items = monthly("Ich selbst", [500.0] * 12)
    items = [k(x.t.datum, x.t.betrag, x.t.gegenpartei, art=INTERN) for x in items]
    items += [k(x.t.datum, x.t.betrag, "MSCI World", art=SPAREN) for x in monthly("x", [50.0] * 12)]
    assert erkennen(items, HEUTE) == []


def test_name_change_after_bank_switch_merged():
    items = monthly("Netzanbieter", [39.99] * 11) + [k(date(2026, 12, 3), -39.99, "NETZANBIETER GMBH")]
    vs = erkennen(items, HEUTE)
    assert len(vs) == 1 and vs[0].anzahl == 12 and not vs[0].fehlt


def test_config_adds_deadline_and_name():
    cfg = [{"match": "netzanbieter", "name": "Internet Zuhause", "laufzeit_ende": "2027-04-15",
            "kuendigungsfrist_monate": 1, "notiz": "Tarif 100 Mbit"}]
    v = erkennen(monthly("NETZANBIETER GMBH", [39.99] * 12), HEUTE, cfg)[0]
    assert v.name == "Internet Zuhause" and v.kuendigen_bis == date(2027, 3, 15) and v.notiz == "Tarif 100 Mbit"
    assert v.tage_bis_frist == (date(2027, 3, 15) - HEUTE).days


def test_config_can_hide_false_positive():
    cfg = [{"match": "^netflix$", "ignorieren": True}]
    assert erkennen(monthly("Netflix", [6.0] * 12), HEUTE, cfg) == []


def test_split_booking_counts_once_per_date():
    # ZWEIT split rule: one bank booking becomes two items (Verein + reserve) with the same counterparty
    items = monthly("Zweitbank", [19.9] * 12, kat="Freizeit") + monthly("Zweitbank", [80.1] * 12, kat="Rücklage")
    items = [x for x in items if x.kategorie == "Freizeit"] + \
            [Klassifiziert(x.t, SPAREN, "sparen") for x in items if x.kategorie == "Rücklage"]
    v = erkennen(items, HEUTE)[0]
    assert v.betrag == 19.9


def test_config_toml_loads_vertraege(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[[vertrag]]\nmatch = "netzanbieter"\nlaufzeit_ende = "2027-04-15"\n', encoding="utf-8")
    assert Config.load(p).vertraege == [{"match": "netzanbieter", "laufzeit_ende": "2027-04-15"}]


def test_vertraege_page_shows_contracts_and_deadline():
    from finanz_sankey.render import vertraege_page
    cfg = [{"match": "netzanbieter", "laufzeit_ende": "2027-01-20", "kuendigungsfrist_monate": 1}]
    vs = erkennen(monthly("Netzanbieter", [39.99] * 12) + monthly("Netflix", [4.0] * 9 + [6.0] * 3), HEUTE, cfg)
    html = vertraege_page(vs, HEUTE)
    assert "Netzanbieter" in html and "Netflix" in html
    assert "45,99" in html  # fixed costs per month
    assert "20.12.2026" in html  # cancel-by date (7 days away) is shown
    assert "4,00" in html and "6,00" in html  # old and new price


def test_index_kpi_fixkosten():
    from finanz_sankey.render import fixkosten_kpi
    vs = erkennen(monthly("Netzanbieter", [39.99] * 12), HEUTE)
    label, value, _ = fixkosten_kpi(vs)
    assert "Fixkosten" in label and "39,99" in value


def test_one_off_amount_is_not_a_price_change():
    v = by_name(erkennen(monthly("Netzanbieter", [39.99] * 10 + [10.86, 39.99]), HEUTE))["Netzanbieter"]
    assert v.vorher is None and v.erhoeht_seit is None


def test_price_decrease_keeps_old_price_without_alert():
    v = by_name(erkennen(monthly("Strom", [59.69] * 8 + [40.89] * 4), HEUTE))["Strom"]
    assert v.vorher == 59.69 and v.erhoeht_seit is None


def test_config_match_joins_different_spellings():
    items = monthly("Lebensversicherung von 1871 a.G.", [50.21] * 11) + [k(date(2026, 12, 3), -50.21, "LEBENSVERS.VON 1871")]
    v = erkennen(items, HEUTE, [{"match": "1871", "name": "BU LV 1871"}])
    assert len(v) == 1 and v[0].name == "BU LV 1871" and v[0].anzahl == 12 and not v[0].fehlt

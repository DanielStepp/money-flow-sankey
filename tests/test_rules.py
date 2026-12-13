from datetime import date

from finanz_sankey.classify import BEWEGUNG, INTERN, SPAREN, Config, Konto, Regel, classify_all
from finanz_sankey.load import Transaction

GIRO = "DE02120300000000202051"
ZWEIT = "DE89370400440532013000"
TR = "DE75512108001245126199"

CFG_SPLIT = Config(
    konten=[Konto("Musterbank Giro", "konsum", GIRO), Konto("Zweitbank Konto", "konsum", ZWEIT),
            Konto("Trade Republic Verrechnungskonto", "konsum", TR)],
    regeln=[
        Regel(match=ZWEIT, feld="gegen_iban", ab="2026-12-03", kategorie="Freizeit", unterkategorie="Sport",
              fester_betrag=19.90, rest="sparen", rest_unterkategorie="Rücklage Verein"),
        Regel(match="freibad|hallenbad", feld="gegenpartei", ab="2026-12-03",
              kategorie="sparen", unterkategorie="Rücklage Verein"),
        Regel(match="^kiosk", feld="gegenpartei", ab="2026-12-03", kategorie="Essen & Trinken"),
    ],
    eigene_namen=["Max Mustermann"],
)


def tx(betrag, datum, **kw):
    return Transaction(datum=datum, betrag=betrag, **kw)


def test_ab_limits_rule():
    before = tx(-4.0, date(2026, 12, 2), konto=GIRO, gegenpartei="Kiosk Nord")
    on = tx(-4.0, date(2026, 12, 3), konto=GIRO, gegenpartei="Kiosk Nord")
    a, b = classify_all([before, on], CFG_SPLIT)
    assert a.kategorie != "Essen & Trinken"
    assert b.kategorie == "Essen & Trinken"


def test_split_rule_side_account():
    items = classify_all([tx(-100.0, date(2026, 12, 27), gegen_iban=ZWEIT, konto=GIRO,
                             gegenpartei="Max Mustermann", zweck="Uebertrag")], CFG_SPLIT)
    assert [(k.art, k.kategorie, k.unterkategorie, round(k.t.betrag, 2)) for k in items] == [
        (BEWEGUNG, "Freizeit", "Sport", -19.90), (SPAREN, "Sparen", "Rücklage Verein", -80.10)]


def test_split_rule_not_before_ab():
    items = classify_all([tx(-100.0, date(2026, 11, 27), gegen_iban=ZWEIT, konto=GIRO,
                             gegenpartei="Max Mustermann", zweck="Uebertrag")], CFG_SPLIT)
    assert len(items) == 1 and items[0].art == INTERN


def test_pool_rule_counts_as_saving():
    [k] = classify_all([tx(-3.5, date(2027, 6, 20), konto=TR, gegenpartei="Freibad")], CFG_SPLIT)
    assert (k.art, k.unterkategorie, k.spar_betrag) == (SPAREN, "Rücklage Verein", 3.5)

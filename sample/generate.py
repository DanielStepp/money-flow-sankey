"""Generate a fake Finanzguru-style export (12 months) for testing. No real data."""
import csv
import random
import sys
from datetime import date

HEADER = ["Buchungstag", "Referenzkonto", "Name Referenzkonto", "Betrag", "Kontostand", "Waehrung",
          "Beguenstigter/Auftraggeber", "IBAN Beguenstigter/Auftraggeber", "Verwendungszweck",
          "Analyse-Hauptkategorie", "Analyse-Unterkategorie", "Analyse-Umbuchung"]
GIRO = ("DE11000000000000000001", "Girokonto")
GIRO2 = ("DE11000000000000000002", "Zweitkonto")
TR = ("DE11000000000000000003", "Trade Republic")


def de(v: float) -> str:
    return f"{v:.2f}".replace(".", ",")


def main(out: str, seed: int = 1) -> None:
    rnd = random.Random(seed)
    rows = []

    def r(d, acc, amt, who, iban, zweck, kat, sub, umb="nein"):
        rows.append([d.strftime("%d.%m.%Y"), acc[0], acc[1], de(amt), "", "EUR", who, iban, zweck, kat, sub, umb])

    for m in range(1, 13):
        y = 2026
        r(date(y, m, 1), GIRO, 3150.00, "Arbeitgeber GmbH", "DE99000000000000000099", "Gehalt", "Einnahmen", "Gehalt")
        r(date(y, m, 2), GIRO, -950.00, "Vermieter", "DE88000000000000000088", "Miete", "Wohnen", "Miete")
        r(date(y, m, 3), GIRO, -85.00, "Stadtwerke", "", "Strom Abschlag", "Wohnen", "Energie")
        r(date(y, m, 5), GIRO, -12.99, "Netflix", "", "Abo", "Freizeit", "Streaming")
        r(date(y, m, 6), GIRO, -39.90, "Sportverein", "", "Mitgliedschaft", "Freizeit", "Sport")
        r(date(y, m, 15), GIRO, -500.00, "Max Mustermann", TR[0], "Sparplan Einzahlung", "Umbuchung", "Umbuchung", "ja")
        r(date(y, m, 15), TR, 500.00, "Max Mustermann", GIRO[0], "Einzahlung", "Umbuchung", "Umbuchung", "ja")
        r(date(y, m, 16), TR, -500.00, "Trade Republic", "", "Sparplan Ausführung ETF", "", "")
        r(date(y, m, 28), TR, 4.10, "Trade Republic", "", "Zinszahlung", "", "")
        r(date(y, m, 20), GIRO, -200.00, "Max Mustermann", GIRO2[0], "Übertrag", "Umbuchung", "Umbuchung", "ja")
        r(date(y, m, 20), GIRO2, 200.00, "Max Mustermann", GIRO[0], "Übertrag", "Umbuchung", "Umbuchung", "ja")
        for _ in range(8):
            r(date(y, m, rnd.randint(1, 28)), GIRO, -round(rnd.uniform(15, 90), 2),
              rnd.choice(["REWE", "EDEKA", "Lidl", "ALDI SUED"]), "", "Kartenzahlung", "Lebensmittel", "Supermarkt")
        for _ in range(3):
            r(date(y, m, rnd.randint(1, 28)), GIRO2, -round(rnd.uniform(10, 60), 2),
              rnd.choice(["Restaurant Bella", "Burger Laden", "Lieferando"]), "", "Kartenzahlung", "Freizeit", "Restaurant")
        if m % 3 == 0:
            r(date(y, m, 10), GIRO, -129.99, "AMAZON EU", "", "Bestellung", "Shopping", "Online")
            r(date(y, m, 18), GIRO, 49.99, "AMAZON EU", "", "Erstattung", "Shopping", "Online")
        r(date(y, m, 22), GIRO, -round(rnd.uniform(5, 40), 2), "Unbekannter Händler", "", "", "", "")
    r(date(2026, 7, 1), GIRO, 1200.00, "Finanzamt", "", "Steuererstattung", "Einnahmen", "Steuer")
    r(date(2026, 8, 5), GIRO, -1800.00, "Reisebuero", "", "Urlaub", "Reisen", "Urlaub")
    r(date(2026, 11, 3), GIRO, -650.00, "PayPal Europe", "", "Kreditkartenabrechnung", "Shopping", "Online")

    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(HEADER)
        w.writerows(sorted(rows, key=lambda x: (x[0][6:], x[0][3:5], x[0][:2])))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "sample/beispiel_export.csv")

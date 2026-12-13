"""Generate a fake export in Finanzguru's format (12 months) for demos and tests. No real data.

The column headers stay German because that is the Finanzguru export format."""
import csv
import random
import sys
from datetime import date

HEADER = ["Buchungstag", "Referenzkonto", "Name Referenzkonto", "Betrag", "Kontostand", "Waehrung",
          "Beguenstigter/Auftraggeber", "IBAN Beguenstigter/Auftraggeber", "Verwendungszweck",
          "Analyse-Hauptkategorie", "Analyse-Unterkategorie", "Analyse-Umbuchung"]
GIRO = ("DE11000000000000000001", "Checking")
GIRO2 = ("DE11000000000000000002", "Second account")
TR = ("DE11000000000000000003", "Trade Republic")


def de(v: float) -> str:
    return f"{v:.2f}".replace(".", ",")


def main(out: str, seed: int = 1) -> None:
    rnd = random.Random(seed)
    rows = []

    def r(d, acc, amt, who, iban, purpose, cat, sub, umb="nein"):
        rows.append([d.strftime("%d.%m.%Y"), acc[0], acc[1], de(amt), "", "EUR", who, iban, purpose, cat, sub, umb])

    for m in range(1, 13):
        y = 2026
        r(date(y, m, 1), GIRO, 3150.00, "Employer Inc", "DE99000000000000000099", "Salary", "Income", "Salary")
        r(date(y, m, 2), GIRO, -950.00, "Landlord", "DE88000000000000000088", "Rent", "Housing", "Rent")
        r(date(y, m, 3), GIRO, -85.00, "City Utilities", "", "Electricity", "Housing", "Energy")
        r(date(y, m, 5), GIRO, -12.99, "Netflix", "", "Subscription", "Leisure", "Streaming")
        r(date(y, m, 6), GIRO, -39.90, "Sports club", "", "Membership", "Leisure", "Sport")
        r(date(y, m, 15), GIRO, -500.00, "Max Mustermann", TR[0], "Savings plan deposit", "Transfer", "Transfer", "ja")
        r(date(y, m, 15), TR, 500.00, "Max Mustermann", GIRO[0], "Deposit", "Transfer", "Transfer", "ja")
        r(date(y, m, 16), TR, -500.00, "Trade Republic", "", "ETF savings plan buy", "", "")
        r(date(y, m, 28), TR, 4.10, "Trade Republic", "", "Interest payment", "", "")
        r(date(y, m, 20), GIRO, -200.00, "Max Mustermann", GIRO2[0], "Transfer to own account", "Transfer", "Transfer", "ja")
        r(date(y, m, 20), GIRO2, 200.00, "Max Mustermann", GIRO[0], "Transfer to own account", "Transfer", "Transfer", "ja")
        for _ in range(8):
            r(date(y, m, rnd.randint(1, 28)), GIRO, -round(rnd.uniform(15, 90), 2),
              rnd.choice(["REWE", "EDEKA", "Lidl", "ALDI SUED"]), "", "Card payment", "Groceries", "Supermarket")
        for _ in range(3):
            r(date(y, m, rnd.randint(1, 28)), GIRO2, -round(rnd.uniform(10, 60), 2),
              rnd.choice(["Restaurant Bella", "Burger Place", "Lieferando"]), "", "Card payment", "Leisure", "Restaurants")
        if m % 3 == 0:
            r(date(y, m, 10), GIRO, -129.99, "AMAZON EU", "", "Order", "Shopping", "Online")
            r(date(y, m, 18), GIRO, 49.99, "AMAZON EU", "", "Refund", "Shopping", "Online")
        r(date(y, m, 22), GIRO, -round(rnd.uniform(5, 40), 2), "Unknown merchant", "", "", "", "")
    r(date(2026, 7, 1), GIRO, 1200.00, "Tax office", "", "Tax refund", "Income", "Tax refund")
    r(date(2026, 8, 5), GIRO, -1800.00, "Travel agency", "", "Vacation", "Travel", "Vacation")
    r(date(2026, 11, 3), GIRO, -650.00, "PayPal Europe", "", "Credit card statement", "Shopping", "Online")

    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(HEADER)
        w.writerows(sorted(rows, key=lambda x: (x[0][6:], x[0][3:5], x[0][:2])))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "sample/example_export.csv")

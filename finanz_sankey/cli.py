"""finanz-sankey: turn Finanzguru/bank CSV exports into a money-flow Sankey.

  finanz-sankey inspect export.csv            # what columns/accounts/categories were found
  finanz-sankey report export.csv -o out.html # Sankey + tables + review list
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from .classify import Config, classify_all, split_bonus
from .load import load_all, read_csv
from .render import eur, page, vergleich_page
from .report import build, earned_bonus, geschaeftsjahre


def _date(s: str) -> date:
    return date.fromisoformat(s)


def cmd_inspect(args, cfg: Config) -> int:
    for p in args.csv:
        txs, mapping = read_csv(p, cfg.spalten)
        print(f"== {p.name}: {len(txs)} Buchungen")
        if not txs:
            continue
        print(f"   Zeitraum: {min(t.datum for t in txs)} … {max(t.datum for t in txs)}")
        print("   Spalten erkannt:")
        for f, c in mapping.items():
            print(f"     {f:15} <- {c}")
        unmapped = list(txs[0].extra)
        if unmapped:
            print(f"   Nicht genutzte Spalten: {', '.join(unmapped)}")
        konten = Counter((t.konto, t.konto_name) for t in txs)
        print("   Konten (für [[konto]] in config.toml):")
        for (k, n), c in konten.most_common():
            print(f"     {c:5}×  {n or '-'}  {k or ''}")
        kats = Counter(t.kategorie or "(leer)" for t in txs)
        print(f"   Kategorien: {', '.join(f'{k} ({c})' for k, c in kats.most_common(25))}")
        print(f"   Als Umbuchung markiert: {sum(t.umbuchung for t in txs)}")
    return 0


def cmd_report(args, cfg: Config) -> int:
    txs = load_all(args.csv, cfg.spalten)
    items = split_bonus(classify_all(txs, cfg), cfg)
    if args.gj is not None:  # fiscal year July..June, e.g. --gj 2025 = Jul 2025 - Jun 2026
        args.von, args.bis = date(args.gj, 7, 1), date(args.gj + 1, 6, 30)
        last = max(t.datum for t in txs)
        if args.bis > last:  # running fiscal year: stop at the last complete month
            args.bis = date(last.year, last.month, 1) - timedelta(days=1)
    a = build(items, args.von, args.bis, tiefe=args.tiefe, pro_monat=args.pro_monat)
    if args.gj is not None:
        a.bonus_verdient, a.bonus_verdient_info = earned_bonus(items, args.gj)
    out = Path(args.output)
    out.write_text(page(a, args.titel, cfg.budget), encoding="utf-8")
    print(f"Geschrieben: {out}  ({len(txs)} Buchungen, {a.monate} Monate)")
    print(f"Einnahmen {eur(a.einnahmen)} · Ausgaben {eur(a.ausgaben)} · Sparen {eur(a.sparen)} "
          f"({a.sparquote:.0%}) · Rest {eur(a.rest)}")
    print(f"Zu prüfen: {len(a.pruefen)} Buchungen")
    if args.csv_out:
        with open(args.csv_out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["Datum", "Betrag", "Konto", "Gegenpartei", "IBAN", "Zweck", "Art", "Kategorie",
                        "Unterkategorie", "Grund", "Hinweis"])
            for k in items:
                t = k.t
                w.writerow([t.datum.isoformat(), f"{t.betrag:.2f}".replace(".", ","), t.konto_name or t.konto,
                            t.gegenpartei, t.gegen_iban, t.zweck, k.art, k.kategorie, k.unterkategorie,
                            k.grund, k.hinweis])
        print(f"Klassifizierte Buchungen: {args.csv_out}")
    return 0


def cmd_vergleich(args, cfg: Config) -> int:
    txs = load_all(args.csv, cfg.spalten)
    items = split_bonus(classify_all(txs, cfg), cfg)
    jahre = geschaeftsjahre(items, max(t.datum for t in txs))
    Path(args.output).write_text(vergleich_page(jahre, budget=cfg.budget), encoding="utf-8")
    print(f"Geschrieben: {args.output}  ({len(jahre)} Geschäftsjahre)")
    for l, a in jahre:
        print(f"  {l:24} Netto {eur(a.planbar):>8}  Ausgaben {eur(a.ausgaben):>8}  Sparquote {a.sparquote_inkl_rest:.0%}")
    return 0


def cmd_site(args, cfg: Config) -> int:
    """All reports as one small website with navigation (open index.html)."""
    txs = load_all(args.csv, cfg.spalten)
    if args.db:
        from .sync.merge import merge_history
        from .sync.store import Store
        txs = merge_history(txs, Store(args.db).transactions(), cfg)
    n = build_site(txs, cfg, Path(args.output), args.tiefe)
    print(f"Website: {Path(args.output) / 'index.html'}  ({n} Seiten)")
    return 0


def build_site(txs, cfg: Config, out: Path, tiefe: int = 2, items=None) -> int:
    """Write all pages into `out`; returns the number of pages. `items`: already classified
    bookings (the sync daemon adds learned categories), else classified here."""
    from . import render
    from .report import geschaeftsjahre
    import plotly.offline

    if items is None:
        items = split_bonus(classify_all(txs, cfg), cfg)
    last = max(t.datum for t in txs)
    out.mkdir(parents=True, exist_ok=True)
    (out / "plotly.min.js").write_text(plotly.offline.get_plotlyjs(), encoding="utf-8")

    bis12 = date(last.year, last.month, 1) - timedelta(days=1)
    von12 = date(bis12.year - 1, bis12.month % 12 + 1, 1) if bis12.month < 12 else date(bis12.year, 1, 1)
    jahre = geschaeftsjahre(items, last)
    pages = [("Letzte 12 Monate", "index.html", None)]
    for label, a in reversed(jahre):
        gj = a.von.year
        pages.append((label.replace(" (bis", " (bis").replace("GJ ", "GJ "), f"gj-{gj}-{str(gj + 1)[2:]}.html", gj))
    pages.append(("Vergleich", "vergleich.html", "vergleich"))
    pages.append(("Verträge", "vertraege.html", "vertraege"))
    from .vertraege import erkennen
    heute = date.today()
    vs = erkennen(items, heute, cfg.vertraege)
    render.PLOTLY_JS, render.NAV = "directory", [(l, h) for l, h, _ in pages]

    for label, href, key in pages:
        render.ACTIVE = href
        if key == "vertraege":
            html_ = render.vertraege_page(vs, heute)
        elif key == "vergleich":
            html_ = vergleich_page(jahre, budget=cfg.budget)
        elif key is None:
            a = build(items, von12, bis12, tiefe=tiefe, pro_monat=True)
            html_ = page(a, f"Letzte 12 Monate ({von12:%m/%Y} – {bis12:%m/%Y}), Ø pro Monat", cfg.budget, vertraege=vs)
        else:
            v, b = date(key, 7, 1), min(date(key + 1, 6, 30), bis12)
            a = build(items, v, b, tiefe=tiefe, pro_monat=True)
            a.bonus_verdient, a.bonus_verdient_info = earned_bonus(items, key)
            html_ = page(a, f"{label}, Ø pro Monat", cfg.budget)
        (out / href).write_text(html_, encoding="utf-8")
    return len(pages)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="finanz-sankey", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-c", "--config", type=Path, default=Path("config.toml"),
                    help="Konten und Regeln (Standard: ./config.toml, optional)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("inspect", help="Export ansehen: Spalten, Konten, Kategorien")
    pi.add_argument("csv", nargs="+", type=Path)

    pr = sub.add_parser("report", help="Sankey-HTML erzeugen")
    pr.add_argument("csv", nargs="+", type=Path)
    pr.add_argument("-o", "--output", default="geldfluss.html")
    pr.add_argument("--csv-out", help="klassifizierte Buchungen als CSV zum Prüfen")
    pr.add_argument("--von", type=_date, help="YYYY-MM-DD")
    pr.add_argument("--bis", type=_date, help="YYYY-MM-DD")
    pr.add_argument("--gj", type=int, help="Geschäftsjahr Juli–Juni, z. B. 2025 = 07/2025–06/2026")
    pr.add_argument("--tiefe", type=int, choices=(1, 2), default=2, help="1 = nur Hauptkategorien")
    pr.add_argument("--pro-monat", action="store_true", help="Werte als Monatsdurchschnitt")
    pr.add_argument("--titel", default="Geldfluss")

    pv = sub.add_parser("vergleich", help="Geschäftsjahre nebeneinander (Ø pro Monat)")
    pv.add_argument("csv", nargs="+", type=Path)
    pv.add_argument("-o", "--output", default="vergleich.html")

    ps = sub.add_parser("site", help="alle Berichte als Website mit Navigation")
    ps.add_argument("csv", nargs="+", type=Path)
    ps.add_argument("-o", "--output", default="site")
    ps.add_argument("--tiefe", type=int, choices=(1, 2), default=2)
    ps.add_argument("--db", type=Path, help="bank.sqlite aus dem Sync dazunehmen")

    for name, hlp in (("daemon", "Bank-Sync dauerhaft (Container)"), ("sync-once", "einmal alles abrufen und bauen")):
        pd = sub.add_parser(name, help=hlp)
        pd.add_argument("--data", type=Path, default=Path("/data"))
        pd.add_argument("--secrets", type=Path, default=Path("/secrets"))
        pd.add_argument("--site", type=Path, default=Path("/site"))
        pd.add_argument("--chat", type=int, default=int(os.environ.get("TELEGRAM_CHAT_ID", "0")),
                        help="Telegram chat id allowed to talk to the bot (or env TELEGRAM_CHAT_ID)")

    args = ap.parse_args(argv)
    if args.cmd in ("daemon", "sync-once"):
        if not args.chat:
            ap.error("--chat or TELEGRAM_CHAT_ID is required")
        import logging
        from .sync.app import build_daemon
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        d, ctx = build_daemon(args.data, args.secrets, args.site, args.chat)
        if args.cmd == "sync-once":
            d.sync_all()
            return 0
        d.run(ctx)
        return 0
    cfg = Config.load(args.config)
    try:
        return {"inspect": cmd_inspect, "report": cmd_report, "vergleich": cmd_vergleich, "site": cmd_site}[args.cmd](args, cfg)
    except ValueError as e:
        print(f"Fehler: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""money-flow-sankey: turn bank / Finanzguru exports into a money-flow Sankey.

  money-flow-sankey inspect export.csv              # columns, accounts and categories found
  money-flow-sankey report export.csv -o out.html   # Sankey + tables + review list
  money-flow-sankey site export.xlsx -o site        # everything as a small website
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
from .render import comparison_page, eur, page
from .report import build, earned_bonus, fiscal_years, fy_range


def _date(s: str) -> date:
    return date.fromisoformat(s)


def _bonus_next_year(cfg: Config) -> bool:
    return bool(cfg.bonus.get("paid_following_year"))


def cmd_inspect(args, cfg: Config) -> int:
    for p in args.csv:
        txs, mapping = read_csv(p, cfg.columns)
        print(f"== {p.name}: {len(txs)} bookings")
        if not txs:
            continue
        print(f"   Period: {min(t.booking_date for t in txs)} … {max(t.booking_date for t in txs)}")
        print("   Columns detected:")
        for f, c in mapping.items():
            print(f"     {f:15} <- {c}")
        unmapped = list(txs[0].extra)
        if unmapped:
            print(f"   Unused columns: {', '.join(unmapped)}")
        accounts = Counter((t.account, t.account_name) for t in txs)
        print("   Accounts (for [[account]] in config.toml):")
        for (k, n), c in accounts.most_common():
            print(f"     {c:5}×  {n or '-'}  {k or ''}")
        cats = Counter(t.category or "(empty)" for t in txs)
        print(f"   Categories: {', '.join(f'{k} ({c})' for k, c in cats.most_common(25))}")
        print(f"   Flagged as transfer: {sum(t.transfer_flag for t in txs)}")
    return 0


def cmd_report(args, cfg: Config) -> int:
    txs = load_all(args.csv, cfg.columns)
    items = split_bonus(classify_all(txs, cfg), cfg)
    sm = cfg.fiscal_year_start_month
    if args.fy is not None:
        args.start, args.end = fy_range(args.fy, sm)
        last = max(t.booking_date for t in txs)
        if args.end > last:  # running fiscal year: stop at the last complete month
            args.end = date(last.year, last.month, 1) - timedelta(days=1)
    a = build(items, args.start, args.end, depth=args.depth, per_month=args.per_month)
    if args.fy is not None and _bonus_next_year(cfg):
        a.bonus_earned, a.bonus_earned_info = earned_bonus(items, args.fy, sm)
    out = Path(args.output)
    out.write_text(page(a, args.title, cfg.budget), encoding="utf-8")
    print(f"Written: {out}  ({len(txs)} bookings, {a.months} months)")
    print(f"Income {eur(a.income)} · Expenses {eur(a.expenses)} · Saved {eur(a.savings)} "
          f"({a.savings_rate:.0%}) · Remainder {eur(a.remainder)}")
    print(f"To review: {len(a.review)} bookings")
    if args.csv_out:
        with open(args.csv_out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["Date", "Amount", "Account", "Counterparty", "IBAN", "Purpose", "Kind", "Category",
                        "Subcategory", "Reason", "Hint"])
            for k in items:
                t = k.t
                w.writerow([t.booking_date.isoformat(), f"{t.amount:.2f}", t.account_name or t.account,
                            t.counterparty, t.counter_iban, t.purpose, k.kind, k.category, k.subcategory,
                            k.reason, k.hint])
        print(f"Classified bookings: {args.csv_out}")
    return 0


def cmd_compare(args, cfg: Config) -> int:
    txs = load_all(args.csv, cfg.columns)
    items = split_bonus(classify_all(txs, cfg), cfg)
    years = fiscal_years(items, max(t.booking_date for t in txs), cfg.fiscal_year_start_month, _bonus_next_year(cfg))
    Path(args.output).write_text(comparison_page(years, budget=cfg.budget, bonus_next_year=_bonus_next_year(cfg)),
                                 encoding="utf-8")
    print(f"Written: {args.output}  ({len(years)} fiscal years)")
    for l, a in years:
        print(f"  {l:24} net {eur(a.plannable):>8}  expenses {eur(a.expenses):>8}  "
              f"savings rate {a.savings_rate_incl_remainder:.0%}")
    return 0


def cmd_site(args, cfg: Config) -> int:
    """All reports as one small website with navigation (open index.html)."""
    txs = load_all(args.csv, cfg.columns)
    if args.db:
        from .sync.merge import merge_history
        from .sync.store import Store
        txs = merge_history(txs, Store(args.db).transactions(), cfg)
    n = build_site(txs, cfg, Path(args.output), args.depth)
    print(f"Website: {Path(args.output) / 'index.html'}  ({n} pages)")
    return 0


def build_site(txs, cfg: Config, out: Path, depth: int = 2, items=None) -> int:
    """Write all pages into `out`; returns the number of pages. `items`: already classified
    bookings (the sync daemon adds learned categories), else classified here."""
    from . import render
    import plotly.offline

    if items is None:
        items = split_bonus(classify_all(txs, cfg), cfg)
    sm, bonus_next = cfg.fiscal_year_start_month, _bonus_next_year(cfg)
    last = max(t.booking_date for t in txs)
    out.mkdir(parents=True, exist_ok=True)
    (out / "plotly.min.js").write_text(plotly.offline.get_plotlyjs(), encoding="utf-8")

    end12 = date(last.year, last.month, 1) - timedelta(days=1)
    start12 = date(end12.year - 1, end12.month % 12 + 1, 1) if end12.month < 12 else date(end12.year, 1, 1)
    years = fiscal_years(items, last, sm, bonus_next)
    pages = [("Last 12 months", "index.html", None)]
    for label, a in reversed(years):
        pages.append((label, f"fy-{a.fy}.html", a.fy))
    pages.append(("Compare", "compare.html", "compare"))
    pages.append(("Contracts", "contracts.html", "contracts"))
    from .contracts import detect
    today = date.today()
    vs = detect(items, today, cfg.contracts)
    render.PLOTLY_JS, render.NAV = "directory", [(l, h) for l, h, _ in pages]

    for label, href, key in pages:
        render.ACTIVE = href
        if key == "contracts":
            html_ = render.contracts_page(vs, today)
        elif key == "compare":
            html_ = comparison_page(years, budget=cfg.budget, bonus_next_year=bonus_next)
        elif key is None:
            a = build(items, start12, end12, depth=depth, per_month=True)
            html_ = page(a, f"Last 12 months ({start12:%Y-%m} – {end12:%Y-%m}), monthly average", cfg.budget,
                         contracts=vs)
        else:
            v, b = fy_range(key, sm)
            a = build(items, v, min(b, end12), depth=depth, per_month=True)
            if bonus_next:
                a.bonus_earned, a.bonus_earned_info = earned_bonus(items, key, sm)
            html_ = page(a, f"{label}, monthly average", cfg.budget)
        (out / href).write_text(html_, encoding="utf-8")
    return len(pages)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="money-flow-sankey", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-c", "--config", type=Path, default=Path("config.toml"),
                    help="accounts and rules (default: ./config.toml, optional)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("inspect", help="look at an export: columns, accounts, categories")
    pi.add_argument("csv", nargs="+", type=Path)

    pr = sub.add_parser("report", help="write one Sankey HTML report")
    pr.add_argument("csv", nargs="+", type=Path)
    pr.add_argument("-o", "--output", default="money-flow.html")
    pr.add_argument("--csv-out", help="write the classified bookings as CSV for checking")
    pr.add_argument("--start", type=_date, help="YYYY-MM-DD")
    pr.add_argument("--end", type=_date, help="YYYY-MM-DD")
    pr.add_argument("--fy", type=int, help="fiscal year (calendar year unless fiscal_year_start_month is set)")
    pr.add_argument("--depth", type=int, choices=(1, 2), default=2, help="1 = main categories only")
    pr.add_argument("--per-month", action="store_true", help="show monthly averages instead of totals")
    pr.add_argument("--title", default="Money flow")

    pv = sub.add_parser("compare", help="fiscal years side by side (monthly averages)")
    pv.add_argument("csv", nargs="+", type=Path)
    pv.add_argument("-o", "--output", default="compare.html")

    ps = sub.add_parser("site", help="all reports as a website with navigation")
    ps.add_argument("csv", nargs="+", type=Path)
    ps.add_argument("-o", "--output", default="site")
    ps.add_argument("--depth", type=int, choices=(1, 2), default=2)
    ps.add_argument("--db", type=Path, help="also include bank.sqlite from the sync daemon")

    for name, hlp in (("daemon", "bank sync, runs forever (container)"), ("sync-once", "fetch everything once and build")):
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
        return {"inspect": cmd_inspect, "report": cmd_report, "compare": cmd_compare, "site": cmd_site}[args.cmd](args, cfg)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

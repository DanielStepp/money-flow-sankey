# money-flow-sankey

[![Live demo](https://img.shields.io/badge/live_demo-open-2ea44f)](https://danielstepp.github.io/money-flow-sankey/)
[![Live demo build](https://github.com/DanielStepp/money-flow-sankey/actions/workflows/demo.yml/badge.svg)](https://github.com/DanielStepp/money-flow-sankey/actions/workflows/demo.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**See where your money goes.** money-flow-sankey turns bank exports (Finanzguru `.xlsx`/`.csv`
or a plain bank CSV) into an interactive money-flow Sankey diagram:
**income → available → expense categories → subcategories**, plus **savings** per target account
and what simply stayed on your accounts.

![Money flow of the last 12 months, generated sample data](docs/screenshot.png)

**[Try the live demo](https://danielstepp.github.io/money-flow-sankey/)**: the full website built from generated sample data, no install needed.

*(Screenshots are made from the generated sample data in `sample/`, not real data.)*

- **Local first:** the output is static HTML (plotly bundled). No cloud, no account, no tracking.
- **Understands own-account transfers:** checking → brokerage counts as saving, checking ↔ checking is
  ignored, credit-card settlements are flagged as possible double counts.
- **A whole website, not one chart:** last 12 months, every fiscal year, a year-to-year comparison,
  planned vs. actual budget, and a **contracts page** that detects recurring payments, price
  increases and cancellation deadlines.
- **Optional automatic bank sync** (Docker): PSD2 via [Enable Banking](https://enablebanking.com)
  (free restricted mode for personal use), Trade Republic via [pytr](https://github.com/pytr-org/pytr),
  plus a small Telegram bot that asks you to categorise unknown counterparties and remembers the answer.

![Contracts page](docs/screenshot-contracts.png)

> Built for German banks and the Finanzguru export format (its German column headers are detected
> automatically), but any CSV with a date and an amount column works: map the columns in `[columns]`.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and Python ≥ 3.11.

```bash
git clone https://github.com/DanielStepp/money-flow-sankey && cd money-flow-sankey
uv sync

# try it with fake data
uv run python sample/generate.py
uv run money-flow-sankey site sample/example_export.csv -o site   # open site/index.html
```

With your own export:

```bash
uv run money-flow-sankey inspect data/export.xlsx      # detected columns, accounts, categories
cp config.example.toml config.toml                     # enter your accounts and your own name
uv run money-flow-sankey site data/export.xlsx -o data/site
```

Put real exports in `data/`; `data/`, `config.toml`, `secrets/` and all `*.csv` except the sample are git-ignored.

Single report instead of the website:

```bash
uv run money-flow-sankey report data/export.csv -o money-flow.html --per-month --csv-out data/classified.csv
```

Options: `--fy 2026` (fiscal year; calendar year unless `fiscal_year_start_month` is set),
`--start 2026-01-01 --end 2026-11-30`, `--depth 1` (main categories only), `--per-month` (monthly average).
Several files at once are merged without double counting overlaps. `money-flow-sankey compare` puts
all fiscal years side by side.

## How bookings are classified

1. **Rules** in `config.toml` (first match wins). Special categories: `internal` (ignore) and `savings`.
   Rules can start at a date (`since`) and split one booking into a fixed part and a remainder
   (`fixed_amount`, `remainder`, `remainder_subcategory`).
2. **Own-account transfers** (counterparty IBAN of a configured account, the export's transfer flag,
   your own name as counterparty, or a savings pattern such as Trade Republic/Tagesgeld):
   spending → savings = **saving**, savings → spending = withdrawal, spending ↔ spending and
   savings ↔ savings = ignored.
3. On **savings accounts**: interest/dividends = income, ETF buys = ignored, card payments = expense.
4. Otherwise the **export's category** (Finanzguru), else "Uncategorized".

Refunds net out inside their category. An optional `[bonus]` section splits an unusually high salary
payment into salary + bonus. The **"Please review"** section lists uncategorised bookings, unclear
transfers and possible double counts.

All options are documented in [`config.example.toml`](config.example.toml).

## Automatic bank sync (optional, Docker)

`deploy/docker-compose.yml` runs two containers: nginx (serves the site behind Basic Auth) and
`sync` (`money-flow-sankey daemon`), which

- fetches PSD2 accounts via Enable Banking every 6 h and Trade Republic at 07:00/19:00,
- rebuilds the website after every fetch,
- asks about unknown counterparties in Telegram at 19:00 and stores the answers as rules (`learned.toml`),
- warns 7 days before a bank consent expires and 30 days before a contract's cancellation deadline.

Setup:

```bash
cd deploy
docker build -f Dockerfile -t money-flow-sankey-sync:local ..
mkdir -p data secrets site && chmod 700 secrets
# secrets/<enable-banking-app-id>.pem   private key of your Enable Banking app
# secrets/telegram_token                token of your own bot (BotFather)
# secrets/tr_credentials                optional: Trade Republic phone and PIN, one per line
# secrets/kuma_push_url                 optional: Uptime Kuma push URL
# secrets/htpasswd                      Basic Auth for the website (htpasswd -c)
# data/config.toml                      your config
# data/finanzguru-*.xlsx                optional: history exports, merged with the fetched bookings
export TELEGRAM_CHAT_ID=<your chat id>
export MONEY_FLOW_SANKEY_BANKS="Your Bank Name,PayPal"      # Enable Banking ASPSP names
export MONEY_FLOW_SANKEY_REDIRECT_URL=https://<your redirect>/eb-callback
docker compose up -d
```

The bot only answers the configured chat id. Send `/connect` to grant bank access (paste the full
redirect URL back into the chat afterwards) and `/status` for the last fetch and consent dates.
Manual run: `docker exec money-flow-sankey-sync money-flow-sankey sync-once`.

**Security notes:** keep `secrets/` readable only by you, never expose the site without auth, and
read the Trade Republic section of the pytr docs before storing a PIN anywhere. Raw bookings stay in
`data/bank.sqlite`; the website only shows aggregates.

## Tests

```bash
uv run pytest
```

## License

MIT

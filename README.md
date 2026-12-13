# finanz-sankey

**See where your money goes.** finanz-sankey turns German bank exports (Finanzguru `.xlsx`/`.csv`
or a plain bank CSV) into an interactive money-flow Sankey diagram:
**income → available → expense categories → subcategories**, plus **savings** per target account
and what simply stayed on your accounts.

![Demo with generated sample data](docs/screenshot.png)

*(Screenshot made from the generated sample data in `sample/`, not real data.)*

- **Local first:** the output is static HTML (plotly bundled). No cloud, no account, no tracking.
- **Understands own-account transfers:** giro → depot counts as saving, giro ↔ giro is ignored,
  credit-card settlements are flagged as possible double counts.
- **A whole website, not one chart:** last 12 months, every fiscal year, a year-to-year comparison,
  planned vs. actual budget, and a **contracts page** that detects recurring payments, price
  increases and notice deadlines.
- **Optional automatic bank sync** (Docker): PSD2 via [Enable Banking](https://enablebanking.com)
  (free restricted mode for personal use), Trade Republic via [pytr](https://github.com/pytr-org/pytr),
  plus a small Telegram bot that asks you to categorise unknown counterparties and remembers the answer.

> The CLI and the generated pages are in German (the tool is built around German banks and
> Finanzguru). Code, comments and this README are English.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and Python ≥ 3.11.

```bash
git clone <this repo> && cd finanz-sankey
uv sync

# try it with fake data
uv run python sample/generate.py sample/beispiel_export.csv
uv run finanz-sankey site sample/beispiel_export.csv -o site   # open site/index.html
```

With your own export:

```bash
uv run finanz-sankey inspect data/export.xlsx      # detected columns, accounts, categories
cp config.example.toml config.toml                 # enter your accounts and your own name
uv run finanz-sankey site data/export.xlsx -o data/site
```

Put real exports in `data/`; `data/`, `config.toml`, `secrets/` and all `*.csv` except the sample are git-ignored.

Single report instead of the website:

```bash
uv run finanz-sankey report data/export.csv -o geldfluss.html --pro-monat --csv-out data/klassifiziert.csv
```

Options: `--gj 2025` (fiscal year July 2025 – June 2026), `--von 2026-01-01 --bis 2026-11-30`,
`--tiefe 1` (main categories only), `--pro-monat` (monthly average). Several files at once are merged
without double counting overlaps.

## How bookings are classified

1. **Rules** in `config.toml` (first match wins). Special categories: `intern` (ignore) and `sparen` (saving).
   Rules can start at a date (`ab`) and split one booking into a fixed part and a rest
   (`fester_betrag`, `rest`, `rest_unterkategorie`).
2. **Own-account transfers** (counterparty IBAN of a configured account, Finanzguru's "Umbuchung" flag,
   your own name as counterparty, or a savings pattern such as Trade Republic/Tagesgeld):
   konsum → spar = **saving**, spar → konsum = withdrawal, konsum ↔ konsum and spar ↔ spar = ignored.
3. On **spar accounts**: interest/dividends = income, ETF buys = ignored, card payments = expense.
4. Otherwise **Finanzguru's category**, else "Unkategorisiert".

Refunds net out inside their category. An optional `[bonus]` section splits an unusually high salary
payment into salary + bonus. The **"Bitte prüfen"** section lists uncategorised bookings, unclear
transfers and possible double counts.

Columns are matched by aliases (`finanz_sankey/load.py`); if `inspect` reports missing columns, map them in
`[spalten]`.

## Automatic bank sync (optional, Docker)

`deploy/docker-compose.yml` runs two containers: nginx (serves the site behind Basic Auth) and
`sync` (`finanz-sankey daemon`), which

- fetches PSD2 accounts via Enable Banking every 6 h and Trade Republic at 07:00/19:00,
- rebuilds the website after every fetch,
- asks about unknown counterparties in Telegram at 19:00 and stores the answers as rules (`gelernt.toml`),
- warns 7 days before a bank consent expires and 30 days before a contract's notice deadline.

Setup:

```bash
cd deploy
docker build -f Dockerfile -t finanz-sankey-sync:local ..
mkdir -p data secrets site && chmod 700 secrets
# secrets/<enable-banking-app-id>.pem   private key of your Enable Banking app
# secrets/telegram_token                token of your own bot (BotFather)
# secrets/tr_credentials                optional: Trade Republic phone and PIN, one per line
# secrets/kuma_push_url                 optional: Uptime Kuma push URL
# secrets/htpasswd                      Basic Auth for the website (htpasswd -c)
# data/config.toml                      your config
export TELEGRAM_CHAT_ID=<your chat id>
export FINANZ_SANKEY_BANKS="Your Bank Name,PayPal"     # Enable Banking ASPSP names
export FINANZ_SANKEY_REDIRECT_URL=https://<your redirect>/eb-callback
docker compose up -d
```

The bot only answers the configured chat id. Send `/verbinden` to grant bank access (paste the full
redirect URL back into the chat afterwards) and `/status` for the last fetch and consent dates.
Manual run: `docker exec finanz-sankey-sync finanz-sankey sync-once`.

**Security notes:** keep `secrets/` readable only by you, never expose the site without auth, and
read the Trade Republic section of the pytr docs before storing a PIN anywhere. Raw bookings stay in
`data/bank.sqlite`; the website only shows aggregates.

## Tests

```bash
uv run pytest
```

## License

MIT

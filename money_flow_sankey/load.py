"""Read bank/Finanzguru CSV exports into Transaction objects.

Column names are matched via aliases because the exact Finanzguru header is not
documented; override them in config.toml under [columns] if detection fails.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

ALIASES: dict[str, list[str]] = {
    "booking_date": ["Buchungstag", "Buchungsdatum", "Datum", "Wertstellung", "Valuta", "Date"],
    "amount": ["Betrag", "Betrag (EUR)", "Umsatz", "Amount", "Analyse-Betrag"],
    "counterparty": ["Beguenstigter/Auftraggeber", "Begünstigter/Auftraggeber", "Empfänger",
                    "Zahlungsempfänger", "Auftraggeber", "Name", "Gegenpartei", "Payee"],
    "counter_iban": ["IBAN Beguenstigter/Auftraggeber", "IBAN Begünstigter/Auftraggeber",
                   "IBAN Gegenkonto", "Gegenkonto", "IBAN"],
    "purpose": ["Verwendungszweck", "Buchungstext", "Beschreibung", "Description"],
    "account": ["Referenzkonto", "IBAN Referenzkonto", "Konto", "Account"],
    "account_name": ["Name Referenzkonto", "Kontoname", "Account Name"],
    "category": ["Analyse-Hauptkategorie", "Hauptkategorie", "Kategorie", "Category"],
    "subcategory": ["Analyse-Unterkategorie", "Unterkategorie", "Subcategory"],
    "transfer": ["Analyse-Umbuchung", "Transfer"],
}
REQUIRED = ("booking_date", "amount")


def _norm(s: str) -> str:
    s = s.strip().lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z0-9]", "", s)


def norm_party(s: str) -> str:
    """Counterparty key: lowercase, umlauts spelled out, only letters/digits, first 20 chars."""
    return _norm(s)[:20]


@dataclass
class Transaction:
    booking_date: date
    amount: float  # negative = money leaves the account
    counterparty: str = ""
    counter_iban: str = ""
    purpose: str = ""
    account: str = ""
    account_name: str = ""
    category: str = ""
    subcategory: str = ""
    transfer_flag: bool = False
    source: str = ""  # file name
    extra: dict = field(default_factory=dict)

    @property
    def counterparty_norm(self) -> str:
        return norm_party(self.counterparty)

    @property
    def text(self) -> str:
        return f"{self.counterparty} {self.purpose}"

    def key(self) -> tuple:
        return (self.booking_date, round(self.amount, 2), self.account, self.counterparty, self.purpose)


def parse_amount(raw: str) -> float:
    s = raw.strip().replace("€", "").replace("EUR", "").replace(" ", "").replace(" ", "")
    if not s:
        raise ValueError("empty amount")
    neg = s.endswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("()-+") if neg else s.rstrip("+")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):  # 1.234,56
            s = s.replace(".", "").replace(",", ".")
        else:  # 1,234.56
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):  # 1.234 = thousands
        s = s.replace(".", "")
    v = float(s)
    return -abs(v) if neg else v


def parse_date(raw: str) -> date:
    s = raw.strip()[:10]
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m.%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unknown date format: {raw!r}")


def _truthy(raw: str) -> bool:
    return _norm(raw) in {"ja", "true", "1", "yes", "x", "wahr"}


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


def detect_columns(header: list[str], overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Map logical field -> actual header name."""
    by_norm = {_norm(h): h for h in header}
    mapping: dict[str, str] = {}
    for fld, aliases in ALIASES.items():
        for alias in aliases:
            if _norm(alias) in by_norm and by_norm[_norm(alias)] not in mapping.values():
                mapping[fld] = by_norm[_norm(alias)]
                break
    for fld, col in (overrides or {}).items():
        if col not in header:
            raise ValueError(f"[columns] {fld} = {col!r} is not in the header: {header}")
        mapping[fld] = col
    missing = [f for f in REQUIRED if f not in mapping]
    if missing:
        raise ValueError(f"Required columns not found: {missing}. Header: {header}. "
                         "Map them in config.toml under [columns].")
    return mapping


def _skip_preamble(text: str) -> str:
    """Some bank exports have metadata lines before the real header: start at the
    first line that contains a date-like alias."""
    lines = text.splitlines()
    date_aliases = {_norm(a) for a in ALIASES["booking_date"]}
    for i, line in enumerate(lines[:30]):
        cells = re.split(r"[;,\t]", line)
        if any(_norm(c.strip('"')) in date_aliases for c in cells):
            return "\n".join(lines[i:])
    return text


def _rows(path: Path) -> tuple[list[str], list[dict]]:
    """Header + rows from CSV or XLSX (Finanzguru exports .xlsx)."""
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import warnings
        import openpyxl
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        it = wb.worksheets[0].iter_rows(values_only=True)
        header = [str(h).strip() if h is not None else f"col{i}" for i, h in enumerate(next(it))]
        rows = [dict(zip(header, r)) for r in it if any(v not in (None, "") for v in r)]
        return header, rows
    text = _skip_preamble(read_text(path))
    first = text.splitlines()[0] if text else ""
    delim = max(";,\t", key=first.count)
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    return list(reader.fieldnames or []), list(reader)


def _as_date(v) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return parse_date(str(v))


def _as_amount(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    return parse_amount(str(v))


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def read_csv(path: Path, overrides: dict[str, str] | None = None) -> tuple[list[Transaction], dict[str, str]]:
    header, rows = _rows(path)
    mapping = detect_columns(header, overrides)
    out: list[Transaction] = []
    for n, row in enumerate(rows, start=2):
        if not _s(row.get(mapping["booking_date"])):
            continue
        try:
            t = Transaction(
                booking_date=_as_date(row[mapping["booking_date"]]),
                amount=_as_amount(row[mapping["amount"]]),
                source=path.name,
            )
        except (ValueError, KeyError) as e:
            raise ValueError(f"{path.name} line {n}: {e}") from e
        for fld in ("counterparty", "counter_iban", "purpose", "account", "account_name", "category", "subcategory"):
            if fld in mapping:
                setattr(t, fld, _s(row.get(mapping[fld])))
        t.counter_iban = t.counter_iban.replace(" ", "").upper()
        if "transfer" in mapping:
            t.transfer_flag = _truthy(_s(row.get(mapping["transfer"])))
        t.extra = {k: v for k, v in row.items() if k not in mapping.values()}
        out.append(t)
    return out, mapping


def load_all(paths: list[Path], overrides: dict[str, str] | None = None) -> list[Transaction]:
    """Load several exports. Overlapping exports are merged: an identical booking
    appears as often as in the file that contains it most often (so two real
    identical coffees on one day survive, but a re-export does not double them)."""
    per_file: list[list[Transaction]] = [read_csv(p, overrides)[0] for p in paths]
    best: Counter = Counter()
    first_seen: dict[tuple, list[Transaction]] = {}
    for txs in per_file:
        c = Counter(t.key() for t in txs)
        for k, n in c.items():
            if n > best[k]:
                best[k] = n
                first_seen[k] = [t for t in txs if t.key() == k]
    result = [t for k in best for t in first_seen[k]]
    result.sort(key=lambda t: t.booking_date)
    return result

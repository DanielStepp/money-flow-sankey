"""Enable Banking (PSD2 account information, restricted mode): any bank Enable Banking supports."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import jwt
import requests

from ..load import Transaction
from .store import ext_id_fallback

API = "https://api.enablebanking.com"
REDIRECT_URL = "https://example.org/eb-callback"  # default; set MONEY_FLOW_SANKEY_REDIRECT_URL (must end in /eb-callback)
COUNTRY = "DE"


class ConsentError(Exception):
    """The consent is expired, revoked or otherwise unusable: the user must renew it."""


class EBError(Exception):
    pass


class EBClient:
    def __init__(self, app_id: str, key_path: Path, session=None, redirect_url: str = REDIRECT_URL):
        self.app_id, self.key = app_id, Path(key_path).read_text()
        self.redirect_url = redirect_url
        self.http = session or requests.Session()

    def _headers(self) -> dict:
        now = int(time.time())
        tok = jwt.encode({"iss": "enablebanking.com", "aud": "api.enablebanking.com", "iat": now, "exp": now + 3600},
                         self.key, algorithm="RS256", headers={"kid": self.app_id})
        return {"Authorization": f"Bearer {tok}"}  # no PSU headers: background fetches only

    def _call(self, method: str, path: str, **kw) -> dict:
        r = self.http.request(method, API + path, headers=self._headers(), timeout=60, **kw)
        if r.status_code in (401, 403) or (r.status_code == 422 and "consent" in r.text.lower()) \
                or (r.status_code == 422 and "session" in r.text.lower()):
            raise ConsentError(f"{method} {path}: {r.status_code} {r.text[:300]}")
        if not r.ok:
            raise EBError(f"{method} {path}: {r.status_code} {r.text[:300]}")
        return r.json()

    def start_auth(self, aspsp: str, state: str) -> str:
        banks = self._call("GET", "/aspsps", params={"country": COUNTRY})["aspsps"]
        bank = next(b for b in banks if b["name"] == aspsp)
        seconds = int(bank.get("maximum_consent_validity") or 90 * 86400)
        until = datetime.now(timezone.utc) + timedelta(seconds=seconds) - timedelta(minutes=5)
        body = {"access": {"valid_until": until.isoformat()}, "aspsp": {"name": aspsp, "country": COUNTRY},
                "state": state, "redirect_url": self.redirect_url, "psu_type": "personal"}
        return self._call("POST", "/auth", json=body)["url"]

    def create_session(self, code: str) -> dict:
        s = self._call("POST", "/sessions", json={"code": code})
        return {"session_id": s["session_id"],
                "accounts": [{"uid": a["uid"], "iban": (a.get("account_id") or {}).get("iban") or ""}
                             for a in s.get("accounts", [])],
                "valid_until": (s.get("access") or {}).get("valid_until")}

    def session_status(self, session_id: str) -> str:
        return self._call("GET", f"/sessions/{session_id}").get("status", "")

    def fetch(self, account_uid: str, date_from: date, longest: bool = False) -> list[dict]:
        base = {"date_from": date_from.isoformat()}
        if longest:
            base["strategy"] = "longest"
        out, ck = [], None
        while True:
            params = dict(base, continuation_key=ck) if ck else dict(base)
            page = self._call("GET", f"/accounts/{account_uid}/transactions", params=params)
            out += [t for t in page.get("transactions", []) if t.get("status") == "BOOK"]
            ck = page.get("continuation_key")
            if not ck:
                return out


def to_transaction(raw: dict, account: str, account_name: str) -> tuple[str, Transaction]:
    debit = raw.get("credit_debit_indicator") == "DBIT"
    amount = abs(float((raw.get("transaction_amount") or {}).get("amount") or 0))
    party = (raw.get("creditor") if debit else raw.get("debtor")) or {}
    party_acc = (raw.get("creditor_account") if debit else raw.get("debtor_account")) or {}
    d = raw.get("booking_date") or raw.get("transaction_date") or raw.get("value_date")
    t = Transaction(booking_date=date.fromisoformat(d[:10]), amount=-amount if debit else amount,
                    counterparty=party.get("name") or "", counter_iban=(party_acc.get("iban") or "").replace(" ", "").upper(),
                    purpose=" | ".join(raw.get("remittance_information") or []), account=account, account_name=account_name)
    return raw.get("entry_reference") or ext_id_fallback(account or account_name, t), t

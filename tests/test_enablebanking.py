import json
from datetime import date
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from money_flow_sankey.sync.enablebanking import ConsentError, EBClient, to_transaction

FIX = Path(__file__).parent / "fixtures"
APP = "00000000-0000-4000-8000-000000000000"


class Resp:
    def __init__(self, status, data):
        self.status_code, self._data, self.ok = status, data, status < 400
        self.text = json.dumps(data)

    def json(self):
        return self._data


class FakeHTTP:
    """Records calls; answers from a list of (method, path-prefix, status, json)."""
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def request(self, method, url, headers=None, params=None, json=None, timeout=None):
        self.calls.append((method, url, headers, params, json))
        for i, (m, p, st, data) in enumerate(self.answers):
            if m == method and url.startswith("https://api.enablebanking.com" + p):
                self.answers.pop(i)
                return Resp(st, data)
        raise AssertionError(f"unexpected call {method} {url}")


@pytest.fixture
def keypair(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    p = tmp_path / "k.pem"
    p.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    return p, key.public_key()


def test_jwt_claims(keypair):
    path, pub = keypair
    tok = EBClient(APP, path, FakeHTTP([]))._headers()["Authorization"].split()[1]
    assert jwt.get_unverified_header(tok)["kid"] == APP
    c = jwt.decode(tok, pub, algorithms=["RS256"], audience="api.enablebanking.com")
    assert c["iss"] == "enablebanking.com" and 0 < c["exp"] - c["iat"] <= 3600


def test_no_psu_headers(keypair):
    http = FakeHTTP([("GET", "/accounts/u1/transactions", 200, {"transactions": [], "continuation_key": None})])
    EBClient(APP, keypair[0], http).fetch("u1", date(2026, 12, 1))
    assert not any(h.lower().startswith("psu-") for h in http.calls[0][2])


def test_fetch_follows_continuation(keypair):
    rows = json.loads((FIX / "eb_bank_tx.json").read_text())
    http = FakeHTTP([
        ("GET", "/accounts/u1/transactions", 200, {"transactions": rows[:1], "continuation_key": "k2"}),
        ("GET", "/accounts/u1/transactions", 200, {"transactions": [], "continuation_key": "k3"}),
        ("GET", "/accounts/u1/transactions", 200, {"transactions": rows[1:2], "continuation_key": None}),
    ])
    got = EBClient(APP, keypair[0], http).fetch("u1", date(2026, 12, 1))
    assert [r["entry_reference"] for r in got] == ["2026120800001", "2026120100002"]
    assert http.calls[1][3] == {"date_from": "2026-12-01", "continuation_key": "k2"}


def test_pending_dropped(keypair):
    rows = json.loads((FIX / "eb_bank_tx.json").read_text())
    http = FakeHTTP([("GET", "/accounts/u1/transactions", 200, {"transactions": rows, "continuation_key": None})])
    got = EBClient(APP, keypair[0], http).fetch("u1", date(2026, 12, 1))
    assert all(r["status"] == "BOOK" for r in got) and len(got) == 2


def test_longest_strategy(keypair):
    http = FakeHTTP([("GET", "/accounts/u1/transactions", 200, {"transactions": [], "continuation_key": None})])
    EBClient(APP, keypair[0], http).fetch("u1", date(2026, 9, 1), longest=True)
    assert http.calls[0][3]["strategy"] == "longest"


def test_to_transaction_bank():
    debit, credit = json.loads((FIX / "eb_bank_tx.json").read_text())[:2]
    ext, t = to_transaction(debit, "DE88", "Musterbank Giro")
    assert ext == "2026120800001"
    assert (t.booking_date, t.amount, t.counterparty, t.counter_iban, t.account, t.account_name) == (
        date(2026, 12, 8), -13.99, "Händler A", "DE00111111111111111111", "DE88", "Musterbank Giro")
    assert t.purpose == "302-0000000-0000000 Händler A Mktp DE | Lastschrift / Belastung"
    _, t2 = to_transaction(credit, "DE88", "Musterbank Giro")
    assert (t2.amount, t2.counterparty, t2.counter_iban) == (3100.0, "Arbeitgeber GmbH", "DE00333333333333333333")


def test_to_transaction_paypal():
    [raw] = json.loads((FIX / "eb_paypal_tx.json").read_text())
    ext, t = to_transaction(raw, "", "PayPal")
    assert (ext, t.booking_date, t.amount, t.counterparty, t.purpose) == (
        "PP0000000001", date(2026, 12, 8), -12.99, "Online Shop", "")


def test_to_transaction_without_reference_uses_fallback():
    [raw] = json.loads((FIX / "eb_paypal_tx.json").read_text())
    raw["entry_reference"] = None
    ext, _ = to_transaction(raw, "", "PayPal")
    assert ext.startswith("h:")


def test_consent_error_on_401(keypair):
    http = FakeHTTP([("GET", "/accounts/u1/transactions", 401, {"message": "Session expired"})])
    with pytest.raises(ConsentError):
        EBClient(APP, keypair[0], http).fetch("u1", date(2026, 12, 1))


def test_start_auth_uses_max_consent(keypair):
    http = FakeHTTP([
        ("GET", "/aspsps", 200, {"aspsps": [{"name": "Musterbank", "country": "DE", "maximum_consent_validity": 15552000}]}),
        ("POST", "/auth", 200, {"url": "https://bank.example/consent"}),
    ])
    url = EBClient(APP, keypair[0], http).start_auth("Musterbank", "st1")
    body = http.calls[1][4]
    assert url == "https://bank.example/consent"
    assert body["aspsp"] == {"name": "Musterbank", "country": "DE"} and body["psu_type"] == "personal"
    assert body["state"] == "st1" and body["redirect_url"] == "https://example.org/eb-callback"
    days = (date.fromisoformat(body["access"]["valid_until"][:10]) - date.today()).days
    assert 178 <= days <= 180

from datetime import date

from money_flow_sankey.load import Transaction
from money_flow_sankey.sync.store import Store, ext_id_fallback


def t(**kw):
    base = dict(booking_date=date(2026, 12, 8), amount=-13.99, counterparty="Händler A", purpose="Bestellung 1",
                account="DE00", account_name="Musterbank Giro", counter_iban="DE99")
    base.update(kw)
    return Transaction(**base)


def test_add_is_idempotent(tmp_path):
    s = Store(tmp_path / "b.sqlite")
    assert s.add_bookings("eb", [("ref1", t(), {"a": 1})]) == 1
    assert s.add_bookings("eb", [("ref1", t(), {"a": 1})]) == 0
    assert s.add_bookings("tr", [("ref1", t(), {})]) == 1  # same id, other source


def test_transactions_roundtrip(tmp_path):
    s = Store(tmp_path / "b.sqlite")
    s.add_bookings("eb", [("ref1", t(), {})])
    [r] = Store(tmp_path / "b.sqlite").transactions()
    assert (r.booking_date, r.amount, r.counterparty, r.purpose, r.account, r.account_name, r.counter_iban, r.source) == (
        date(2026, 12, 8), -13.99, "Händler A", "Bestellung 1", "DE00", "Musterbank Giro", "DE99", "eb")


def test_state_json_roundtrip(tmp_path):
    s = Store(tmp_path / "b.sqlite")
    assert s.get("x", 5) == 5
    s.put("x", {"valid_until": "2027-06-01", "accounts": ["a"]})
    assert Store(tmp_path / "b.sqlite").get("x") == {"valid_until": "2027-06-01", "accounts": ["a"]}


def test_failures_in_a_row(tmp_path):
    s = Store(tmp_path / "b.sqlite")
    s.log_run("tr", False, "boom")
    s.log_run("tr", False, "boom")
    s.log_run("eb:Musterbank", True)
    assert s.failures_in_a_row("tr") == 2
    s.log_run("tr", True)
    assert s.failures_in_a_row("tr") == 0


def test_ext_id_fallback_stable():
    assert ext_id_fallback("DE00", t()) == ext_id_fallback("DE00", t())
    assert ext_id_fallback("DE00", t()) != ext_id_fallback("DE00", t(amount=-14.0))

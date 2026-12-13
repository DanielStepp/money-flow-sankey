import json
import re
from datetime import date
from pathlib import Path

import pytest

from money_flow_sankey.classify import SAVING, FLOW, Config, Account, Rule, classify
from money_flow_sankey.sync.traderepublic import TRClient, TRSessionExpired, to_transaction

FIX = Path(__file__).parent / "fixtures"
TR = "DE75512108001245126199"
EVENTS = {e["id"]: e for e in json.loads((FIX / "tr_events.json").read_text())}

# the two TR rules from the real config.toml
CFG = Config(accounts=[Account("Trade Republic clearing account", "spending", TR)], rules=[
    Rule(match="(limit|stop|market)?-?(buy|sell)-?order|kauforder|verkaufsorder|sparplan ausgef|^long \\d|^short \\d",
          field="purpose", category="savings", subcategory="Depot (Trade Republic)"),
    Rule(match="^(long|short|turbo|call|put) ", field="counterparty", category="savings",
          subcategory="Depot (Trade Republic)")])


@pytest.mark.parametrize("ev_id,amount,party,purpose,day", [
    ("ev-card-1", -23.45, "Händler B", "", 9),
    ("ev-in-1", 800.0, "Max Mustermann", "Eingang", 8),
    ("ev-sp-1", -250.0, "MSCI World", "Sparplan ausgeführt", 9),
    ("ev-int-1", 5.81, "Zinsen", "2 % p.a.", 1),
])
def test_mapping(ev_id, amount, party, purpose, day):
    ext, t = to_transaction(EVENTS[ev_id], TR)
    assert ext == ev_id
    assert (t.amount, t.counterparty, t.purpose, t.booking_date, t.account) == (amount, party, purpose, date(2026, 12, day), TR)


def test_savings_plan_is_saving():
    _, t = to_transaction(EVENTS["ev-sp-1"], TR)
    assert classify(t, CFG).kind == SAVING


def test_card_payment_is_expense_with_merchant():
    _, t = to_transaction(EVENTS["ev-card-1"], TR)
    k = classify(t, CFG)
    assert k.kind == FLOW and k.t.counterparty == "Händler B"


def test_buy_order_is_saving():
    _, t = to_transaction(EVENTS["ev-buy-1"], TR)
    assert classify(t, CFG).kind == SAVING


def test_canceled_and_amountless_events_skipped():
    assert to_transaction(EVENTS["ev-cancel-1"], TR) is None
    assert to_transaction(EVENTS["ev-info-1"], TR) is None


def test_saveback_skipped():  # paid by TR, no cash leaves the account
    assert to_transaction(EVENTS["ev-sb-1"], TR) is None


def test_no_order_methods_used():
    src = (Path(__file__).parents[1] / "money_flow_sankey/sync/traderepublic.py").read_text()
    assert not re.search(r"market_order|limit_order|stop_market_order|payout|create_savings_plan|"
                         r"change_savings_plan|cancel_", src)


class FakeApi:
    def __init__(self, resumes):
        self.resumes = resumes

    def resume_websession(self):
        return self.resumes


def test_fetch_without_session_raises(tmp_path):
    c = TRClient("+490", "0000", tmp_path, api=FakeApi(False))
    assert c.has_session() is False
    with pytest.raises(TRSessionExpired):
        c.fetch_events(30)


def test_pending_tr_event_skipped():
    ev = dict(EVENTS["ev-card-1"], status="PENDING")
    assert to_transaction(ev, TR) is None


def test_dividend_reinvestment_skipped():
    # dividend goes straight into shares; TR never books the dividend on the cash account
    ev = dict(EVENTS["ev-card-1"], eventType="DIVIDEND_REINVESTMENT_TRADE_EXECUTED", title="Microsoft",
              subtitle="Reinvestition", amount={"value": -0.04})
    assert to_transaction(ev, TR) is None


def test_fetch_events_times_out(tmp_path, monkeypatch):
    import asyncio
    import pytr.timeline

    class Hanging:
        def __init__(self, *a, **kw):
            self.events = []

        async def tl_loop(self):
            await asyncio.sleep(60)
    monkeypatch.setattr(pytr.timeline, "Timeline", Hanging)

    class Api:
        def resume_websession(self):
            return True
    c = TRClient("+49", "0000", tmp_path, api=Api())
    with pytest.raises(TimeoutError):
        c.fetch_events(timeout=0.1)

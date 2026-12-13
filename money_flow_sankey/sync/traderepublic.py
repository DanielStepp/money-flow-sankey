"""Trade Republic via pytr (unofficial web API), read-only.

Only session handling and timeline reads are used. pytr's API object could also trade
or pay out money: this module must never call such methods (a test greps for them).
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from pathlib import Path

from ..load import Transaction

SKIP_TYPES = ("saveback", "dividend_reinvestment")  # no cash moves: bonus or dividend goes straight into shares


class TRSessionExpired(Exception):
    """No valid web session: the user has to confirm a new login in the TR app."""


class TRClient:
    def __init__(self, phone: str, pin: str, workdir: Path, api=None):
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        if api is None:
            from pytr.api import TradeRepublicApi
            api = TradeRepublicApi(phone_no=phone, pin=pin, save_cookies=True,
                                   cookies_file=str(self.workdir / "cookies.txt"), use_v2_login=True, waf_token=None)
        self.api = api

    def has_session(self) -> bool:
        return bool(self.api.resume_websession())

    def login_start(self) -> int:
        """Starts a login; TR sends a push to the phone. Returns the countdown in seconds."""
        return int(self.api.initiate_weblogin())

    def login_wait(self) -> None:
        """Blocks until the login is confirmed in the TR app (TimeoutError otherwise); saves the session."""
        self.api.complete_weblogin()

    def fetch_events(self, days: int = 30, timeout: float = 300) -> list[dict]:
        """Timeline events of the last `days`; raises TimeoutError if TR's websocket hangs."""
        if not self.has_session():
            raise TRSessionExpired("Trade Republic session expired")
        from pytr.timeline import Timeline
        tl = Timeline(self.api, self.workdir, not_before=time.time() - days * 86400, store_event_database=False)
        asyncio.run(asyncio.wait_for(tl.tl_loop(), timeout))
        return list(tl.events)


def to_transaction(ev: dict, account: str) -> tuple[str, Transaction] | None:
    value = (ev.get("amount") or {}).get("value")
    etype = (ev.get("eventType") or "").lower()
    if value is None or (ev.get("status") or "").upper() != "EXECUTED" or any(s in etype for s in SKIP_TYPES):
        return None
    d = datetime.fromisoformat(ev["timestamp"][:19]).date()
    t = Transaction(booking_date=d, amount=float(value), counterparty=ev.get("title") or "", purpose=ev.get("subtitle") or "",
                    account=account, account_name="Trade Republic clearing account")
    return ev["id"], t

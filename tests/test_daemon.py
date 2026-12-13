from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from money_flow_sankey.classify import Config, Account
from money_flow_sankey.load import Transaction
from money_flow_sankey.sync.daemon import Daemon
from money_flow_sankey.sync.enablebanking import ConsentError
from money_flow_sankey.sync.store import Store
from money_flow_sankey.sync.traderepublic import TRSessionExpired

TZ = ZoneInfo("Europe/Berlin")
GIRO = "DE02120300000000202051"
TR = "DE75512108001245126199"


class Clock:
    def __init__(self, dt):
        self.now = dt

    def __call__(self):
        return self.now


class FakeBot:
    chat_id = 123456789

    def __init__(self):
        self.msgs = []

    def send(self, text, buttons=None):
        self.msgs.append((text, buttons))
        return {"message_id": len(self.msgs)}


def eb_row(ref, amount, party, d="2026-12-14"):
    return {"entry_reference": ref, "transaction_amount": {"amount": str(amount)}, "creditor": {"name": party},
            "credit_debit_indicator": "DBIT", "status": "BOOK", "booking_date": d, "remittance_information": ["x"]}


class FakeEB:
    def __init__(self):
        self.calls, self.fail = [], {}

    def fetch(self, uid, date_from, longest=False):
        self.calls.append(uid)
        if uid in self.fail:
            raise self.fail[uid]
        return [eb_row(f"{uid}-1", 10, "Neuer Laden")]


class FakeTR:
    def __init__(self):
        self.calls, self.expired, self.logins = 0, False, 0

    def fetch_events(self, days=30):
        self.calls += 1
        if self.expired:
            raise TRSessionExpired()
        return [{"id": f"tr-{self.calls}", "timestamp": "2026-12-14T08:00:00.000+0000", "title": "Händler T",
                 "subtitle": None, "amount": {"value": -5.0}, "eventType": "card", "status": "EXECUTED"}]

    def login_start(self):
        self.logins += 1
        return 120

    def login_wait(self):
        pass


@pytest.fixture
def env(tmp_path):
    clock = Clock(datetime(2026, 12, 14, 10, 0, tzinfo=TZ))
    store = Store(tmp_path / "b.sqlite")
    store.put("consent:Musterbank", {"session_id": "s", "accounts": [{"uid": "ucd", "iban": GIRO}],
                                    "valid_until": "2027-06-10T00:00:00+00:00"})
    store.put("consent:PayPal", {"session_id": "p", "accounts": [{"uid": "upp", "iban": ""}],
                                 "valid_until": "2027-06-10T00:00:00+00:00"})
    builds = []
    cfg = Config(accounts=[Account("Musterbank Giro", "spending", GIRO), Account("PayPal", "spending", "", "^PayPal$"),
                         Account("Trade Republic clearing account", "spending", TR)])
    hist = [Transaction(booking_date=date(2026, 12, 1), amount=-3, counterparty="Rewe", account=GIRO, category="Food & drinks")]
    d = Daemon(store=store, bot=FakeBot(), eb=FakeEB(), tr=FakeTR(), history=hist, config_loader=lambda: cfg,
               builder=lambda txs, cfg, items: builds.append(len(txs)), clock=clock, kuma=lambda: pings.append(1),
               tr_account=TR)
    pings = []
    return d, clock, builds, pings


def test_eb_every_6_hours(env):
    d, clock, *_ = env
    d.tick()
    assert sorted(d.eb.calls) == ["ucd", "upp"]
    clock.now += timedelta(hours=5)
    d.tick()
    assert len(d.eb.calls) == 2
    clock.now += timedelta(hours=1, minutes=1)
    d.tick()
    assert len(d.eb.calls) == 4


def test_tr_only_at_7_and_19(env):
    d, clock, *_ = env
    clock.now = datetime(2026, 12, 14, 6, 59, tzinfo=TZ)
    d.tick()
    assert d.tr.calls == 0
    clock.now = datetime(2026, 12, 14, 7, 0, tzinfo=TZ)
    d.tick()
    d.tick()
    assert d.tr.calls == 1
    clock.now = datetime(2026, 12, 14, 18, 59, tzinfo=TZ)
    d.tick()
    assert d.tr.calls == 1
    clock.now = datetime(2026, 12, 14, 19, 0, tzinfo=TZ)
    d.tick()
    assert d.tr.calls == 2


def test_questions_after_19_run_once(env):
    d, clock, *_ = env
    d.tick()  # 10:00: bookings arrive, no questions yet
    assert not any("Which category" in m for m, _ in d.bot.msgs)
    clock.now = datetime(2026, 12, 14, 19, 0, tzinfo=TZ)
    d.tick()
    asked = [m for m, _ in d.bot.msgs if "Which category" in m]
    assert {("Neuer Laden" in m) or ("Händler T" in m) for m in asked} == {True} and len(asked) == 2
    clock.now += timedelta(minutes=5)
    d.tick()
    assert len([m for m, _ in d.bot.msgs if "Which category" in m]) == 2


def test_consent_error_once_other_bank_continues(env):
    d, clock, *_ = env
    d.eb.fail["ucd"] = ConsentError("401")
    d.tick()
    clock.now += timedelta(hours=7)
    d.tick()
    warn = [m for m, _ in d.bot.msgs if "musterbank" in m.lower() and "/connect" in m]
    assert len(warn) == 1
    assert d.eb.calls.count("upp") == 2 and d.eb.calls.count("ucd") == 1  # broken consent not retried


def test_tr_session_expired_one_message_no_login(env):
    d, clock, *_ = env
    d.tr.expired = True
    clock.now = datetime(2026, 12, 14, 7, 0, tzinfo=TZ)
    d.tick()
    clock.now = datetime(2026, 12, 14, 19, 0, tzinfo=TZ)
    d.tick()
    msgs = [(m, b) for m, b in d.bot.msgs if "Trade Republic" in m and "login" in m]
    assert len(msgs) == 1 and msgs[0][1] == [[("Log in now", "tr:login")]]
    assert d.tr.logins == 0


def test_alert_after_two_failures(env):
    d, clock, *_ = env
    d.eb.fail["upp"] = RuntimeError("timeout")
    d.tick()
    assert not any("failed" in m for m, _ in d.bot.msgs)
    clock.now += timedelta(hours=6, minutes=1)
    d.tick()
    assert len([m for m, _ in d.bot.msgs if "PayPal" in m and "failed" in m]) == 1


def test_rebuild_once_per_tick_with_new_bookings(env):
    d, clock, builds, _ = env
    d.tick()
    assert len(builds) == 1
    clock.now += timedelta(minutes=1)
    d.tick()  # nothing due, nothing new
    assert len(builds) == 1


def test_kuma_only_after_clean_cycle(env):
    d, clock, _, pings = env
    d.eb.fail["upp"] = RuntimeError("x")
    d.tick()
    assert pings == []
    d.eb.fail.clear()
    clock.now += timedelta(hours=6, minutes=1)
    d.tick()
    assert pings == [1]


def test_consent_expiry_warning_once(env):
    d, clock, *_ = env
    d.store.put("consent:PayPal", {"session_id": "p", "accounts": [{"uid": "upp", "iban": ""}],
                                   "valid_until": "2026-12-20T00:00:00+00:00"})
    d.tick()
    clock.now += timedelta(days=1)
    d.tick()
    warn = [m for m, _ in d.bot.msgs if "PayPal" in m and "expires" in m]
    assert len(warn) == 1 and "2026-12-20" in warn[0]


def test_bad_config_keeps_last_good(env, tmp_path):
    d, clock, builds, _ = env
    good = d.config_loader()
    calls = {"n": 0}

    def loader():
        calls["n"] += 1
        raise ValueError("Zeile 3 kaputt")
    d.config_loader = loader
    d.tick()
    clock.now += timedelta(minutes=1)
    d.tick()
    assert d.cfg is good and len([m for m, _ in d.bot.msgs if "config.toml" in m]) == 1


def test_tr_login_flow_triggers_fetch(env):
    d, clock, *_ = env
    d.tr.expired = False
    d.tr_login_blocking()
    assert d.tr.logins == 1 and d.store.get("tr_force") is True
    d.tick()
    assert d.tr.calls == 1 and any("logged in" in m for m, _ in d.bot.msgs)


def test_accounts_mapped_to_config_names(env):
    d, *_ = env
    d.tick()
    names = {(t.account, t.account_name) for t in d.store.transactions()}
    assert (GIRO, "Musterbank Giro") in names and ("", "PayPal") in names


def test_sync_all_runs_everything_and_rebuilds(env):
    d, clock, builds, _ = env
    d.sync_all()
    assert sorted(d.eb.calls) == ["ucd", "upp"] and d.tr.calls == 1 and len(builds) == 1


def test_build_daemon_wiring(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from money_flow_sankey.sync.app import build_daemon
    data, secrets, site = tmp_path / "data", tmp_path / "secrets", tmp_path / "site"
    for p in (data, secrets, site):
        p.mkdir()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (secrets / "00000000-0000-4000-8000-000000000000.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (secrets / "telegram_token").write_text("123:abc\n")
    (data / "config.toml").write_text('[[account]]\nname = "Trade Republic clearing account"\niban = "DE70"\n')
    d, ctx = build_daemon(data, secrets, site, chat=123456789)
    assert d.tr is None  # no tr_credentials yet
    assert d.eb.app_id == "00000000-0000-4000-8000-000000000000" and ctx.bot.chat_id == 123456789
    assert d.tr_account == "DE70" and d.heartbeat == data / "heartbeat"


# ---- final review fixes ----
class FlakyBot(FakeBot):
    def __init__(self):
        super().__init__()
        self.fail_next = False

    def send(self, text, buttons=None):
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("telegram down")
        return super().send(text, buttons)


def test_consent_message_retried_when_telegram_fails(env):
    d, clock, *_ = env
    d.bot = FlakyBot()
    d.bot.fail_next = True
    d.eb.fail["ucd"] = ConsentError("401")
    d.tick()
    assert not (d.store.get("consent:Musterbank") or {}).get("broken")  # not marked: message never arrived
    clock.now += timedelta(hours=6, minutes=1)
    d.tick()
    assert (d.store.get("consent:Musterbank") or {}).get("broken")
    assert len([m for m, _ in d.bot.msgs if "musterbank" in m.lower() and "/connect" in m]) == 1


def test_expiry_warning_retried_when_telegram_fails(env):
    d, clock, *_ = env
    d.store.put("consent:PayPal", {"session_id": "p", "accounts": [{"uid": "upp", "iban": ""}],
                                   "valid_until": "2026-12-20T00:00:00+00:00"})
    d.bot = FlakyBot()
    d.eb.fail["ucd"] = d.eb.fail["upp"] = RuntimeError("skip")  # keep EB quiet
    d.bot.fail_next = True
    try:
        d.check_consents()
    except RuntimeError:
        pass
    d.check_consents()
    assert len([m for m, _ in d.bot.msgs if "expires" in m]) == 1


def test_rebuild_uses_fresh_config(env):
    d, clock, builds, _ = env
    seen = []
    d.builder = lambda txs, cfg, items: seen.append(cfg)
    new_cfg = Config()
    d.config_loader = lambda: new_cfg
    d.rebuild()
    assert seen == [new_cfg]


def test_questions_without_tr(env):
    d, clock, *_ = env
    d.tr = None
    clock.now = datetime(2026, 12, 14, 19, 0, tzinfo=TZ)
    d.tick()
    assert any("Which category" in m for m, _ in d.bot.msgs)


def test_paypal_without_iban_gets_configured_name(env):
    d, *_ = env
    cfg = Config(accounts=[Account("Musterbank Giro", "spending", GIRO), Account("PayPal (privat)", "spending", "", "^x$")])
    d.config_loader = lambda: cfg
    d.tick()
    assert ("", "PayPal (privat)") in {(t.account, t.account_name) for t in d.store.transactions()}


def _contract_items(party, amounts, start=date(2026, 1, 3)):
    from money_flow_sankey.classify import FLOW, Classified
    out, d = [], start
    for b in amounts:
        out.append(Classified(Transaction(booking_date=d, amount=-b, counterparty=party), FLOW, "Subscriptions"))
        d = date(d.year + (d.month == 12), d.month % 12 + 1, d.day)
    return out


def test_contract_price_increase_notified_once(env):
    d, clock, *_ = env
    items = _contract_items("Netflix", [4.0] * 9 + [6.0] * 3)  # rise on 2026-10-03, last 2026-12-03
    d.items = lambda: ([], items)
    d.check_contracts()
    d.check_contracts()
    msgs = [m for m, _ in d.bot.msgs if "Netflix" in m]
    assert len(msgs) == 1 and "4.00" in msgs[0] and "6.00" in msgs[0]


def test_old_price_increase_not_notified(env):
    d, *_ = env
    items = _contract_items("Rent", [1125.0] * 2 + [1175.0] * 10)  # rise 2026-03-03
    d.items = lambda: ([], items)
    d.check_contracts()
    assert not d.bot.msgs


def test_contract_deadline_notified_once(env):
    d, clock, *_ = env
    d.cfg.contracts = [{"match": "netzanbieter", "term_end": "2027-02-01", "notice_months": 1}]
    items = _contract_items("Netzanbieter", [39.99] * 12)
    d.items = lambda: ([], items)
    d.check_contracts()  # 2026-12-14: cancel by 2027-01-01 = 18 days
    clock.now += timedelta(days=1)
    d.check_contracts()
    msgs = [m for m, _ in d.bot.msgs if "Netzanbieter" in m]
    assert len(msgs) == 1 and "2027-01-01" in msgs[0]


def test_tick_checks_contracts_daily(env):
    d, clock, *_ = env
    calls = []
    d.check_contracts = lambda: calls.append(1)
    d.tick()
    clock.now += timedelta(minutes=1)
    d.tick()
    assert calls == [1]


def test_site_rebuilt_daily_without_new_bookings(env):
    d, clock, builds, _ = env
    d.tick()  # new bookings -> 1 build
    clock.now += timedelta(minutes=1)
    d.tick()
    assert len(builds) == 1  # same day, nothing new
    clock.now += timedelta(days=1)
    d.eb.fail["ucd"] = d.eb.fail["upp"] = RuntimeError("x")  # no new bookings
    d.tr = None
    d.tick()
    assert len(builds) == 2  # dates on the contracts page stay current


def test_watchdog_expires_after_30_minutes():
    from money_flow_sankey.sync.daemon import watchdog_expired
    t0 = datetime(2026, 12, 14, 10, 0, tzinfo=TZ)
    assert not watchdog_expired(t0, t0 + timedelta(minutes=29))
    assert watchdog_expired(t0, t0 + timedelta(minutes=31))


def test_daily_backup_keeps_14(env, tmp_path):
    d, clock, *_ = env
    d.backup_dir = tmp_path / "backup"
    gel = tmp_path / "learned.toml"
    gel.write_text("# x\n")
    d.learned = gel
    for _ in range(16):
        d.tick()
        clock.now += timedelta(days=1)
    files = sorted(p.name for p in d.backup_dir.iterdir())
    assert len([f for f in files if f.endswith(".sqlite")]) == 14
    assert any(f.startswith("learned-") for f in files)
    import sqlite3
    newest = sorted(d.backup_dir.glob("bank-*.sqlite"))[-1]
    assert sqlite3.connect(newest).execute("select count(*) from bookings").fetchone()[0] > 0


def test_failure_alert_says_what_to_do(env):
    d, clock, *_ = env
    d.eb.fail["upp"] = RuntimeError("timeout")
    d.tick()
    clock.now += timedelta(hours=6, minutes=1)
    d.tick()
    msg = [m for m, _ in d.bot.msgs if "failed" in m][0]
    assert "/status" in msg

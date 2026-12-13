"""Scheduler: fetch banks, ask categories, warn about consents, rebuild the website."""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from ..classify import BEWEGUNG, Config, classify_all, split_bonus
from ..load import Transaction
from . import enablebanking, traderepublic
from .categorise import apply_mapping, learn_mapping, open_questions
from .enablebanking import ConsentError
from .merge import merge_history
from .store import Store
from .telegram import ASPSPS, BotContext, send_question
from .traderepublic import TRSessionExpired

log = logging.getLogger("finanz-sync")
TZ = ZoneInfo("Europe/Berlin")
EB_INTERVAL = timedelta(hours=6)
TR_SLOTS = (7, 19)
QUESTION_HOUR = 19
MAX_QUESTIONS = 10
WARN_BEFORE = timedelta(days=7)
ERHOEHUNG_NEU_TAGE = 120  # price increases older than this are history, not news
FRIST_TAGE = 30
WATCHDOG = timedelta(minutes=30)  # no finished tick for this long -> exit, Docker restarts the container
BACKUPS_KEEP = 14


def watchdog_expired(last: datetime, now: datetime) -> bool:
    return now - last > WATCHDOG


class Daemon:
    def __init__(self, store: Store, bot, eb, tr, history: list[Transaction], config_loader: Callable[[], Config],
                 builder: Callable, clock: Callable[[], datetime] = lambda: datetime.now(TZ),
                 kuma: Callable[[], None] | None = None, tr_konto: str = "", heartbeat: Path | None = None,
                 backup_dir: Path | None = None, gelernt: Path | None = None,
                 banks: tuple[str, ...] = ASPSPS):
        self.store, self.bot, self.eb, self.tr = store, bot, eb, tr
        self.history, self.config_loader, self.builder = history, config_loader, builder
        self.clock, self.kuma, self.tr_konto, self.heartbeat = clock, kuma, tr_konto, heartbeat
        self.backup_dir, self.gelernt, self.banks = backup_dir, gelernt, tuple(banks)
        self.mapping = learn_mapping(history)
        self.cfg = config_loader()
        self._cfg_error = ""
        self._lock = threading.Lock()

    # ---------- helpers ----------
    def now(self) -> datetime:
        return self.clock().astimezone(TZ)

    def _reload_config(self) -> None:
        try:
            self.cfg = self.config_loader()
            self._cfg_error = ""
        except Exception as e:  # keep the last good config
            if str(e) != self._cfg_error:
                self._cfg_error = str(e)
                self.bot.send(f"config.toml fehlerhaft, ich rechne mit der letzten guten Version weiter: {e}")

    def items(self):
        txs = merge_history(self.history, self.store.transactions(), self.cfg)
        return txs, apply_mapping(split_bonus(classify_all(txs, self.cfg), self.cfg), self.mapping)

    def kategorien(self) -> list[str]:
        _, items = self.items()
        since = self.now().date() - timedelta(days=365)
        c = Counter(k.kategorie for k in items if k.art == BEWEGUNG and k.t.betrag < 0 and k.t.datum >= since
                    and k.kategorie not in ("Unkategorisiert", "Einnahmen"))
        rest = sorted(set(self.cfg.budget.get("kategorien", {})) - set(c))
        return [k for k, _ in c.most_common()] + rest

    def rebuild(self) -> None:
        with self._lock:
            self._reload_config()  # picks up gelernt.toml right after a Telegram answer
            txs, items = self.items()
            self.builder(txs, self.cfg, items)

    def _konto_for(self, aspsp: str, iban: str) -> tuple[str, str]:
        for k in self.cfg.konten:
            if iban and k.iban == iban.replace(" ", "").upper():
                return iban, k.name
        if not iban:  # PayPal has no IBAN: use the configured account whose name mentions the provider
            for k in self.cfg.konten:
                if aspsp.lower() in k.name.lower():
                    return "", k.name
        return iban, (iban or aspsp)

    def _fail(self, src: str, name: str, e: Exception) -> None:
        log.warning("%s failed: %s", src, e)
        self.store.log_run(src, False, str(e))
        if self.store.failures_in_a_row(src) == 2:
            self.bot.send(f"{name}: Abruf zweimal hintereinander fehlgeschlagen ({str(e)[:150]}). "
                          "Details mit /status. Ich versuche es weiter; bei einem Freigabe-Problem hilft /verbinden.")

    # ---------- jobs ----------
    def sync_eb(self, aspsp: str) -> int:
        src, name = f"eb:{aspsp}", aspsp
        consent = self.store.get(f"consent:{aspsp}")
        new = 0
        try:
            for acc in consent["accounts"]:
                konto, konto_name = self._konto_for(aspsp, acc.get("iban", ""))
                known = [t.datum for t in self.store.transactions() if t.quelle == src and t.konto_name == konto_name]
                start = (max(known) - timedelta(days=5)) if known else self.now().date() - timedelta(days=365)
                rows = self.eb.fetch(acc["uid"], start, longest=not known)
                new += self.store.add_bookings(src, [(*enablebanking.to_transaction(r, konto, konto_name), r)
                                                     for r in rows])
            self.store.log_run(src, True)
        except ConsentError as e:
            self.store.log_run(src, False, str(e))
            # message first: if Telegram is down, nothing is marked and the next run tries again
            self.bot.send(f"Die Freigabe für {name} ist abgelaufen oder wurde widerrufen. "
                          "Bitte /verbinden senden und neu bestätigen.")
            consent["broken"] = True
            self.store.put(f"consent:{aspsp}", consent)
            return new
        except Exception as e:
            self._fail(src, name, e)
            raise
        finally:
            self.store.put(f"last_try:{src}", self.now().isoformat())
        return new

    def sync_tr(self) -> int:
        try:
            rows = []
            for ev in self.tr.fetch_events(30):
                m = traderepublic.to_transaction(ev, self.tr_konto)
                if m:
                    rows.append((*m, ev))
            new = self.store.add_bookings("tr", rows)
            self.store.log_run("tr", True)
            self.store.put("tr_login_notified", "")
            return new
        except TRSessionExpired:
            today = self.now().date().isoformat()
            if self.store.get("tr_login_notified") != today:
                self.bot.send("Trade Republic: Anmeldung abgelaufen. Tippe auf den Knopf und bestätige dann in der App.",
                              [[("Jetzt anmelden", "tr:login")]])
                self.store.put("tr_login_notified", today)
            return 0
        except Exception as e:
            self._fail("tr", "Trade Republic", e)
            raise

    def tr_login_blocking(self) -> None:
        try:
            self.tr.login_start()
            self.tr.login_wait()
        except Exception as e:
            self.bot.send(f"Trade Republic: Anmeldung fehlgeschlagen ({str(e)[:120]}). Später erneut versuchen.")
            return
        self.store.put("tr_force", True)
        self.store.put("tr_login_notified", "")
        self.bot.send("✅ Trade Republic angemeldet. Ich hole die Buchungen.")

    def start_tr_login(self) -> None:
        threading.Thread(target=self.tr_login_blocking, daemon=True).start()

    def ask_questions(self) -> None:
        _, items = self.items()
        qs = self.store.get("questions", {})
        known = {q["party_norm"] for q in qs.values()}
        fetched = [k for k in items if k.t.quelle == "tr" or k.t.quelle.startswith("eb:")]  # not the history
        todo = [q for q in open_questions(fetched) if q.party_norm not in known]
        if not todo:
            return
        kats = self.kategorien()
        ctx = BotContext(self.store, self.bot, self.eb, None, lambda: kats, self.start_tr_login, self.rebuild, self.banks)
        for q in todo[:MAX_QUESTIONS]:
            send_question(ctx, q, kats)

    def check_consents(self) -> None:
        for aspsp in self.banks:
            c = self.store.get(f"consent:{aspsp}")
            if not c or not c.get("valid_until") or c.get("warned") or c.get("broken"):
                continue
            until = datetime.fromisoformat(c["valid_until"])
            if until - self.now() <= WARN_BEFORE:
                self.bot.send(f"Die Freigabe für {aspsp} läuft am {until:%d.%m.%Y} ab. "
                              "Bitte /verbinden senden und neu bestätigen.")
                c["warned"] = True
                self.store.put(f"consent:{aspsp}", c)

    def sync_all(self) -> None:
        """Manual run: everything now, regardless of the schedule."""
        self._reload_config()
        for aspsp in self.banks:
            c = self.store.get(f"consent:{aspsp}")
            if c and not c.get("broken"):
                try:
                    self.sync_eb(aspsp)
                except Exception:
                    pass
        if self.tr is not None:
            try:
                self.sync_tr()
            except Exception:
                pass
        self.rebuild()

    def check_vertraege(self) -> None:
        """Telegram once per price increase (recent) and once per cancellation deadline (30 days ahead)."""
        from ..render import eur2
        from ..vertraege import erkennen
        today = self.now().date()
        _, items = self.items()
        for v in erkennen(items, today, self.cfg.vertraege):
            if v.erhoeht_seit and (today - v.erhoeht_seit).days <= ERHOEHUNG_NEU_TAGE:
                key = f"vertrag_erh:{v.key}:{v.betrag:.2f}"
                if not self.store.get(key):
                    self.bot.send(f"📈 {v.name} ist teurer geworden: {eur2(v.vorher)} → {eur2(v.betrag)} "
                                  f"({v.intervall}, seit {v.erhoeht_seit:%d.%m.%Y}).")
                    self.store.put(key, True)
            if v.kuendigen_bis and 0 <= v.tage_bis_frist <= FRIST_TAGE:
                key = f"vertrag_frist:{v.key}:{v.kuendigen_bis.isoformat()}"
                if not self.store.get(key):
                    self.bot.send(f"⏰ {v.name}: Kündigungsfrist am {v.kuendigen_bis:%d.%m.%Y} "
                                  f"(in {v.tage_bis_frist} Tagen, Laufzeit endet {v.laufzeit_ende:%d.%m.%Y}). "
                                  "Kündigen oder Tarif vergleichen?")
                    self.store.put(key, True)

    def backup(self) -> None:
        """Daily copy of the booking database and the learned rules; keeps the newest BACKUPS_KEEP."""
        import shutil
        import sqlite3
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        day = self.now().date().isoformat()
        dst = sqlite3.connect(self.backup_dir / f"bank-{day}.sqlite")
        with self.store.lock:
            self.store.db.backup(dst)
        dst.close()
        if self.gelernt and self.gelernt.exists():
            shutil.copy2(self.gelernt, self.backup_dir / f"gelernt-{day}.toml")
        for pattern in ("bank-*.sqlite", "gelernt-*.toml"):
            for old in sorted(self.backup_dir.glob(pattern))[:-BACKUPS_KEEP]:
                old.unlink()

    # ---------- schedule ----------
    def _eb_due(self, aspsp: str) -> bool:
        c = self.store.get(f"consent:{aspsp}")
        if not c or c.get("broken"):
            return False
        last = self.store.get(f"last_try:eb:{aspsp}")
        return not last or self.now() - datetime.fromisoformat(last) >= EB_INTERVAL

    def _tr_slot_due(self) -> str | None:
        now = self.now()
        slots = [h for h in TR_SLOTS if now.hour >= h]
        if not slots:
            return None
        slot = f"{now.date().isoformat()}-{slots[-1]:02d}"
        return slot if self.store.get("tr_slot") != slot else None

    def tick(self) -> None:
        self._reload_config()
        ran, ok, new = False, True, 0
        for aspsp in self.banks:
            if self._eb_due(aspsp):
                ran = True
                try:
                    new += self.sync_eb(aspsp)
                except Exception:
                    ok = False
                ok = ok and not (self.store.get(f"consent:{aspsp}") or {}).get("broken")
        slot = self._tr_slot_due()
        if self.tr is not None and (slot or self.store.get("tr_force")):
            ran = True
            if slot:
                self.store.put("tr_slot", slot)
            self.store.put("tr_force", False)
            try:
                new += self.sync_tr()
            except Exception:
                ok = False
        today = self.now().date().isoformat()
        if new or self.store.get("rebuilt_day") != today:  # daily too: deadlines and "missing" depend on the date
            self.rebuild()
            self.store.put("rebuilt_day", today)
        tr_done = self.tr is None or self.store.get("tr_slot") == f"{today}-{QUESTION_HOUR:02d}"
        if self.now().hour >= QUESTION_HOUR and self.store.get("questions_day") != today and tr_done:
            self.store.put("questions_day", today)
            self.ask_questions()
        if self.store.get("consents_checked") != today:
            self.check_consents()
            self.store.put("consents_checked", today)
        if self.backup_dir and self.store.get("backup_day") != today:
            try:
                self.backup()
                self.store.put("backup_day", today)
            except Exception as e:
                log.warning("backup failed: %s", e)
        if self.store.get("vertraege_checked") != today:
            try:
                self.check_vertraege()
            finally:
                self.store.put("vertraege_checked", today)
        if ran and ok and self.kuma:
            try:
                self.kuma()
            except Exception as e:
                log.warning("kuma push failed: %s", e)

    def run(self, poll_ctx: BotContext | None = None) -> None:  # pragma: no cover (runs in the container)
        from .telegram import poll_once
        if poll_ctx:
            def poll_loop():
                while True:
                    try:
                        poll_once(poll_ctx)
                    except Exception as e:
                        log.warning("telegram poll: %s", e)
                        time.sleep(10)
            threading.Thread(target=poll_loop, daemon=True).start()
        self._last_tick = self.now()

        def watchdog():
            while True:
                time.sleep(60)
                if watchdog_expired(self._last_tick, self.now()):
                    log.error("no finished run for %s, exiting so Docker restarts the container", WATCHDOG)
                    os._exit(1)
        threading.Thread(target=watchdog, daemon=True).start()
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("tick failed")
            self._last_tick = self.now()
            if self.heartbeat:
                self.heartbeat.write_text(self.now().isoformat())
            time.sleep(60)

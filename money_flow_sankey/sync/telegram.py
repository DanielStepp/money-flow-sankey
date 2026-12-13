"""Own Telegram bot (long polling, no webhook): consent links, TR login, category questions, status."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

import requests

from .categorise import Question, add_learned_rule
from .store import Store

ASPSPS = ("Musterbank", "PayPal")  # test default only; set with MONEY_FLOW_SANKEY_BANKS (Enable Banking ASPSP names)
HELP = ("Commands: /connect (grant bank access), /status (last fetch, consents). "
        "After granting access, paste the full address of the error page here.")
UNKNOWN = "This link does not belong to an open request. Please start /connect again."


class Bot:
    def __init__(self, token: str, chat_id: int, session=None):
        self.url = f"https://api.telegram.org/bot{token}/"
        self.chat_id = int(chat_id)
        self.http = session or requests.Session()

    def call(self, method: str, **payload) -> dict:
        r = self.http.post(self.url + method, json=payload, timeout=70)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"telegram {method}: {data.get('description')}")
        return data["result"]

    def send(self, text: str, buttons: list[list[tuple[str, str]]] | None = None) -> dict:
        payload = {"chat_id": self.chat_id, "text": text, "disable_web_page_preview": True}
        if buttons:
            payload["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row]
                                                           for row in buttons]}
        return self.call("sendMessage", **payload)

    def poll(self, offset: int | None, timeout: int = 50) -> list[dict]:
        p = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            p["offset"] = offset
        return self.call("getUpdates", **p)

    def answer_callback(self, cb_id: str, text: str = "") -> None:
        self.call("answerCallbackQuery", callback_query_id=cb_id, text=text)


@dataclass
class BotContext:
    store: Store
    bot: Bot
    eb: object  # EBClient (or a fake in tests)
    learned: Path
    categories: Callable[[], list[str]]  # expense categories, most used first
    start_tr_login: Callable[[], None]
    rebuild: Callable[[], None]
    banks: tuple[str, ...] = ASPSPS


def _eur(x: float) -> str:
    return f"{x:,.2f} €"


def _rows(pairs: list[tuple[str, str]], per_row: int = 2) -> list[list[tuple[str, str]]]:
    return [pairs[i:i + per_row] for i in range(0, len(pairs), per_row)]


def send_question(ctx: BotContext, q: Question, cats: list[str]) -> str:
    """One message per unknown counterparty; returns the question id used in the buttons."""
    with ctx.store.lock:
        qs = ctx.store.get("questions", {})
        qid = str(max((int(k) for k in qs), default=0) + 1)
        qs[qid] = {"party_norm": q.party_norm, "counterparty": q.counterparty, "cats": cats, "answered": False}
        ctx.store.put("questions", qs)
    lines = [f"New counterparty: {q.counterparty}"]
    for t in q.examples[:3]:
        lines.append(f"• {t.booking_date:%Y-%m-%d}  {_eur(t.amount)}  {t.purpose[:60]}".rstrip())
    lines.append("Which category?")
    buttons = [(k, f"cat:{qid}:{i}") for i, k in enumerate(cats[:8])]
    buttons += [("Transfer/internal", f"cat:{qid}:i"), ("Other…", f"more:{qid}")]
    ctx.bot.send("\n".join(lines), _rows(buttons))
    return qid


def _answer(ctx: BotContext, qid: str, idx: str) -> str:
    with ctx.store.lock:
        qs = ctx.store.get("questions", {})
        q = qs.get(qid)
        if not q or q["answered"]:
            return "Already answered."
        cat = "internal" if idx == "i" else q["cats"][int(idx)]
        add_learned_rule(ctx.learned, q["party_norm"], cat)
        q["answered"] = True
        ctx.store.put("questions", qs)
    ctx.bot.send(f"✓ {q['counterparty']} → {'Transfer/internal' if cat == 'internal' else cat}")
    ctx.rebuild()
    return "Saved"


def _more(ctx: BotContext, qid: str) -> None:
    q = ctx.store.get("questions", {}).get(qid)
    if q and not q["answered"]:
        ctx.bot.send(f"All categories for {q['counterparty']}:",
                     _rows([(k, f"cat:{qid}:{i}") for i, k in enumerate(q["cats"])]))


def _connect(ctx: BotContext) -> None:
    pending = ctx.store.get("pending_auth", {})
    for aspsp in ctx.banks:
        state = str(uuid.uuid4())
        url = ctx.eb.start_auth(aspsp, state)
        pending[state] = {"aspsp": aspsp, "created": datetime.now(timezone.utc).isoformat()}
        ctx.bot.send(f"Grant access for {aspsp}: {url}\nThen paste the full address of the error page here.")
    ctx.store.put("pending_auth", pending)


def _callback_url(ctx: BotContext, text: str) -> None:
    q = parse_qs(urlparse(text.strip()).query)
    state = (q.get("state") or [""])[0]
    pending = ctx.store.get("pending_auth", {})
    if state not in pending:
        ctx.bot.send(UNKNOWN)
        return
    aspsp = pending.pop(state)["aspsp"]
    ctx.store.put("pending_auth", pending)
    if "error" in q:
        desc = (q.get("error_description") or q["error"])[0]
        ctx.bot.send(f"{aspsp}: access denied or cancelled ({desc}). Please start /connect again.")
        return
    try:
        s = ctx.eb.create_session(q["code"][0])
    except Exception as e:  # expired code, network: tell the user instead of killing the bot
        ctx.bot.send(f"{aspsp}: connecting failed ({str(e)[:120]}). Please start /connect again.")
        return
    ctx.store.put(f"consent:{aspsp}", s)
    until = s.get("valid_until") or ""
    ctx.bot.send(f"✅ {aspsp} connected ({len(s['accounts'])} account(s)), valid until "
                 f"{datetime.fromisoformat(until):%Y-%m-%d}." if until else f"✅ {aspsp} connected.")


def _status(ctx: BotContext) -> None:
    lines = []
    for src, name in [(f"eb:{b}", b) for b in ctx.banks] + [("tr", "Trade Republic")]:
        r = ctx.store.last_run(src)
        lines.append(f"{name}: " + (f"{r[0][:16].replace('T', ' ')} UTC {'ok' if r[1] else 'error: ' + r[2][:80]}"
                                    if r else "no fetch yet"))
    for aspsp in ctx.banks:
        c = ctx.store.get(f"consent:{aspsp}")
        if c and c.get("broken"):
            lines.append(f"Consent {aspsp}: expired/revoked, please /connect")
        else:
            lines.append(f"Consent {aspsp}: " + (f"until {datetime.fromisoformat(c['valid_until']):%Y-%m-%d}"
                                                  if c and c.get("valid_until") else "none"))
    ctx.bot.send("\n".join(lines))


def handle_update(update: dict, ctx: BotContext) -> None:
    if "callback_query" in update:
        cq = update["callback_query"]
        if ((cq.get("message") or {}).get("chat") or {}).get("id") != ctx.bot.chat_id:
            return
        data = cq.get("data") or ""
        note = ""
        if data.startswith("cat:"):
            _, qid, idx = data.split(":", 2)
            note = _answer(ctx, qid, idx)
        elif data.startswith("more:"):
            _more(ctx, data.split(":", 1)[1])
        elif data == "tr:login":
            ctx.bot.send("Trade Republic: please confirm the login in the Trade Republic app now.")
            ctx.start_tr_login()
        ctx.bot.answer_callback(cq["id"], note)
        return
    m = update.get("message") or {}
    if (m.get("chat") or {}).get("id") != ctx.bot.chat_id:
        return
    text = (m.get("text") or "").strip()
    if text.startswith("/connect"):
        _connect(ctx)
    elif text.startswith("/status"):
        _status(ctx)
    elif "eb-callback?" in text:
        _callback_url(ctx, text)
    else:
        ctx.bot.send(HELP)


def poll_once(ctx: BotContext, timeout: int = 50) -> None:
    offset = ctx.store.get("tg_offset")
    for u in ctx.bot.poll(offset, timeout):
        ctx.store.put("tg_offset", u["update_id"] + 1)
        handle_update(u, ctx)

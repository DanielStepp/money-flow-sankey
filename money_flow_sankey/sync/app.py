"""Wire the daemon from the directories mounted into the container."""
from __future__ import annotations

import os
from pathlib import Path

import requests

from ..classify import Config
from ..load import load_all
from .daemon import Daemon
from .enablebanking import EBClient
from .store import Store
from .telegram import Bot, BotContext
from .traderepublic import TRClient

TR_ACCOUNT_NAME = "Trade Republic clearing account"


def build_daemon(data: Path, secrets: Path, site: Path, chat: int) -> tuple[Daemon, BotContext]:
    from ..cli import build_site
    data, secrets, site = Path(data), Path(secrets), Path(site)
    history = load_all(sorted(data.glob("finanzguru-*.xlsx"))) if list(data.glob("finanzguru-*.xlsx")) else []
    config_loader = lambda: Config.load(data / "config.toml")  # noqa: E731
    cfg = config_loader()
    pem = next(secrets.glob("*.pem"))
    banks = tuple(b.strip() for b in os.environ.get("MONEY_FLOW_SANKEY_BANKS", "").split(",") if b.strip())
    redirect = os.environ.get("MONEY_FLOW_SANKEY_REDIRECT_URL")
    eb = EBClient(pem.stem, pem, redirect_url=redirect) if redirect else EBClient(pem.stem, pem)
    tr = None
    creds = secrets / "tr_credentials"
    if creds.exists():
        phone, pin = creds.read_text().split()[:2]
        tr = TRClient(phone, pin, data / "tr")
    kuma = None
    kuma_file = secrets / "kuma_push_url"
    if kuma_file.exists():
        url = kuma_file.read_text().strip()
        kuma = lambda: requests.get(url, timeout=10)  # noqa: E731
    tr_account = next((k.iban for k in cfg.accounts if k.name == TR_ACCOUNT_NAME), "")
    store = Store(data / "bank.sqlite")
    bot = Bot((secrets / "telegram_token").read_text().strip(), chat)
    d = Daemon(store=store, bot=bot, eb=eb, tr=tr, history=history, config_loader=config_loader,
               builder=lambda txs, cfg, items: build_site(txs, cfg, site, items=items),
               kuma=kuma, tr_account=tr_account, heartbeat=data / "heartbeat",
               backup_dir=data / "backup", learned=data / "learned.toml", banks=banks)
    ctx = BotContext(store=store, bot=bot, eb=eb, learned=data / "learned.toml", categories=d.categories,
                     start_tr_login=d.start_tr_login, rebuild=d.rebuild, banks=banks)
    return d, ctx

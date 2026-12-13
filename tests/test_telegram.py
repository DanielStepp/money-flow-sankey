from datetime import date
from pathlib import Path

from finanz_sankey.load import Transaction
from finanz_sankey.sync.categorise import Question
from finanz_sankey.sync.store import Store
from finanz_sankey.sync.telegram import Bot, BotContext, handle_update, send_question

CHAT = 123456789
KATS = ["Essen & Trinken", "Lifestyle", "Freizeit", "Mobilitaet", "Wohnen", "Shopping", "Gesundheit",
        "Versicherungen", "Drogerie", "Sonstiges"]


class FakeTG:
    def __init__(self):
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url.rsplit("/", 1)[1], json))

        class R:
            ok = True
            status_code = 200

            @staticmethod
            def json():
                return {"ok": True, "result": {"message_id": 1} if not url.endswith("getUpdates") else []}
        return R()

    def sent(self):
        return [j for m, j in self.calls if m == "sendMessage"]


class FakeEB:
    def __init__(self):
        self.auth, self.codes = [], []

    def start_auth(self, aspsp, state):
        self.auth.append((aspsp, state))
        return f"https://bank.example/{aspsp}"

    def create_session(self, code):
        self.codes.append(code)
        return {"session_id": "s1", "accounts": [{"uid": "u1", "iban": "DE88"}], "valid_until": "2027-06-11T00:00:00+00:00"}


def ctx(tmp_path, eb=None, **kw):
    calls = {"rebuild": 0, "tr": 0}
    tg = FakeTG()
    c = BotContext(store=Store(tmp_path / "b.sqlite"), bot=Bot("TOKEN", CHAT, tg), eb=eb or FakeEB(),
                   gelernt=tmp_path / "gelernt.toml", kategorien=lambda: KATS,
                   start_tr_login=lambda: calls.__setitem__("tr", calls["tr"] + 1),
                   rebuild=lambda: calls.__setitem__("rebuild", calls["rebuild"] + 1))
    return c, tg, calls


def msg(text, chat=CHAT):
    return {"update_id": 1, "message": {"message_id": 5, "chat": {"id": chat}, "text": text}}


def cb(data, chat=CHAT):
    return {"update_id": 2, "callback_query": {"id": "c1", "data": data,
                                                "message": {"message_id": 7, "chat": {"id": chat}}}}


def ask(c):
    q = Question("neuerladen", "Neuer Laden", [Transaction(datum=date(2026, 12, 9), betrag=-12.5, zweck="Einkauf")])
    return send_question(c, q, KATS)


def test_foreign_chat_ignored(tmp_path):
    c, tg, calls = ctx(tmp_path)
    qid = ask(c)
    handle_update(cb(f"kat:{qid}:0", chat=999), c)
    handle_update(msg("/verbinden", chat=999), c)
    assert not (tmp_path / "gelernt.toml").exists() and c.eb.auth == [] and calls["rebuild"] == 0


def test_question_has_top8_intern_and_more(tmp_path):
    c, tg, _ = ctx(tmp_path)
    ask(c)
    m = tg.sent()[-1]
    labels = [b["text"] for row in m["reply_markup"]["inline_keyboard"] for b in row]
    assert labels[:8] == KATS[:8] and "Umbuchung/intern" in labels and "Andere…" in labels
    assert "Neuer Laden" in m["text"] and "12,50" in m["text"]
    assert all(len(b["callback_data"].encode()) <= 64 for row in m["reply_markup"]["inline_keyboard"] for b in row)


def test_category_button_writes_rule_and_rebuilds(tmp_path):
    c, tg, calls = ctx(tmp_path)
    qid = ask(c)
    handle_update(cb(f"kat:{qid}:2"), c)
    txt = (tmp_path / "gelernt.toml").read_text()
    assert 'match = "^neuerladen"' in txt and 'kategorie = "Freizeit"' in txt
    assert calls["rebuild"] == 1
    handle_update(cb(f"kat:{qid}:3"), c)  # second tap on an answered question: nothing new
    assert (tmp_path / "gelernt.toml").read_text() == txt


def test_intern_button(tmp_path):
    c, _, _ = ctx(tmp_path)
    qid = ask(c)
    handle_update(cb(f"kat:{qid}:i"), c)
    assert 'kategorie = "intern"' in (tmp_path / "gelernt.toml").read_text()


def test_more_button_lists_all(tmp_path):
    c, tg, _ = ctx(tmp_path)
    qid = ask(c)
    handle_update(cb(f"mehr:{qid}"), c)
    labels = [b["text"] for row in tg.sent()[-1]["reply_markup"]["inline_keyboard"] for b in row]
    assert labels == KATS


def test_verbinden_sends_links_and_remembers_state(tmp_path):
    c, tg, _ = ctx(tmp_path)
    handle_update(msg("/verbinden"), c)
    assert [a for a, _ in c.eb.auth] == ["Musterbank", "PayPal"]
    assert any("https://bank.example/Musterbank" in m["text"] for m in tg.sent())


def test_pasted_url_unknown_state(tmp_path):
    c, tg, _ = ctx(tmp_path)
    handle_update(msg("https://example.org/eb-callback?state=alt&code=abc"), c)
    assert tg.sent()[-1]["text"] == "Dieser Link gehört zu keiner offenen Anfrage. Bitte /verbinden neu starten."
    assert c.eb.codes == []


def test_pasted_url_with_error(tmp_path):
    c, tg, _ = ctx(tmp_path)
    handle_update(msg("/verbinden"), c)
    state = c.eb.auth[0][1]
    handle_update(msg(f"https://example.org/eb-callback?state={state}&error=access_denied&error_description=Abgelehnt"), c)
    assert "Abgelehnt" in tg.sent()[-1]["text"] and c.eb.codes == []


def test_pasted_url_valid_saves_consent(tmp_path):
    c, tg, _ = ctx(tmp_path)
    handle_update(msg("/verbinden"), c)
    state = c.eb.auth[0][1]
    handle_update(msg(f"https://example.org/eb-callback?state={state}&code=c0de"), c)
    assert c.eb.codes == ["c0de"]
    cons = c.store.get("consent:Musterbank")
    assert cons["session_id"] == "s1" and cons["valid_until"].startswith("2027-06-11")
    assert "Musterbank" in tg.sent()[-1]["text"]
    handle_update(msg(f"https://example.org/eb-callback?state={state}&code=c0de"), c)  # replay: state used up
    assert c.eb.codes == ["c0de"]


def test_random_text_gets_help(tmp_path):
    c, tg, _ = ctx(tmp_path)
    handle_update(msg("hallo"), c)
    assert "/status" in tg.sent()[-1]["text"]


def test_tr_login_button(tmp_path):
    c, tg, calls = ctx(tmp_path)
    handle_update(cb("tr:login"), c)
    assert calls["tr"] == 1 and "App" in tg.sent()[-1]["text"]


def test_status(tmp_path):
    c, tg, _ = ctx(tmp_path)
    c.store.put("consent:PayPal", {"valid_until": "2027-06-11T00:00:00+00:00"})
    c.store.log_run("tr", True)
    handle_update(msg("/status"), c)
    t = tg.sent()[-1]["text"]
    assert "PayPal" in t and "11.06.2027" in t and "Trade Republic" in t


def test_pasted_url_session_error_reported(tmp_path):
    class BadEB(FakeEB):
        def create_session(self, code):
            raise RuntimeError("422 code expired")
    c, tg, _ = ctx(tmp_path, eb=BadEB())
    handle_update(msg("/verbinden"), c)
    state = c.eb.auth[0][1]
    handle_update(msg(f"https://example.org/eb-callback?state={state}&code=old"), c)
    assert "fehlgeschlagen" in tg.sent()[-1]["text"] and c.store.get("consent:Musterbank") is None


def test_status_shows_broken_consent(tmp_path):
    c, tg, _ = ctx(tmp_path)
    c.store.put("consent:Musterbank", {"valid_until": "2027-06-11T00:00:00+00:00", "broken": True})
    handle_update(msg("/status"), c)
    assert "abgelaufen/widerrufen" in tg.sent()[-1]["text"]


def test_learned_category_keeps_transfers(tmp_path):
    c, _, _ = ctx(tmp_path)
    qid = ask(c)
    handle_update(cb(f"kat:{qid}:5"), c)
    assert "umbuchung_behalten = true" in (tmp_path / "gelernt.toml").read_text()


def test_question_state_updates_hold_the_store_lock(tmp_path):
    c, _, _ = ctx(tmp_path)
    held = []
    real = c.store.lock

    class Spy:
        def __enter__(self):
            held.append(True)
            return real.__enter__()

        def __exit__(self, *a):
            return real.__exit__(*a)
    c.store.lock = Spy()
    qid = ask(c)
    handle_update(cb(f"kat:{qid}:0"), c)
    assert len(held) >= 2

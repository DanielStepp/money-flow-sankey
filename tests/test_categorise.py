from datetime import date

from money_flow_sankey.classify import FLOW, INTERNAL, Config, Classified, classify_all
from money_flow_sankey.load import Transaction
from money_flow_sankey.sync.categorise import add_learned_rule, apply_mapping, learn_mapping, norm_party, open_questions


def t(party, cat="", sub="", amount=-10.0, d=date(2026, 12, 9)):
    return Transaction(booking_date=d, amount=amount, counterparty=party, category=cat, subcategory=sub)


def test_norm_party():
    assert norm_party("REWE Markt GmbH") == norm_party("Rewe markt gmbh 123")[:len(norm_party("REWE Markt GmbH"))]
    assert norm_party("Bäckerei Müller & Söhne KG Musterstadt") == "baeckereimuellersoeh"
    assert len(norm_party("x" * 50)) == 20


def test_mapping_threshold_80_percent():
    hist = [t("Rewe", "Food & drinks", "Supermarket")] * 4 + [t("Rewe", "Haushalt")]
    hist += [t("Aral", "Mobilitaet")] * 3 + [t("Aral", "Food & drinks")] * 2
    m = learn_mapping(hist)
    assert m[norm_party("Rewe")] == ("Food & drinks", "Supermarket")
    assert norm_party("Aral") not in m


def test_apply_mapping_only_uncategorised():
    m = {norm_party("Rewe"): ("Food & drinks", "Supermarket")}
    items = [Classified(t("REWE"), FLOW, "Uncategorized"),
             Classified(t("REWE"), FLOW, "Haushalt"),
             Classified(t("REWE"), INTERNAL, "Transfer")]
    out = apply_mapping(items, m)
    assert [(k.category, k.subcategory) for k in out] == [
        ("Food & drinks", "Supermarket"), ("Haushalt", ""), ("Transfer", "")]
    assert out[0].reason == "learned from history"


def test_one_question_per_counterparty():
    items = [Classified(t("Neuer Laden"), FLOW, "Uncategorized"),
             Classified(t("Neuer Laden GmbH", d=date(2026, 12, 10)), FLOW, "Uncategorized"),
             Classified(t("Anderer"), FLOW, "Uncategorized"),
             Classified(t("Bekannt"), FLOW, "Haushalt")]
    qs = open_questions(items)
    # "Neuer Laden" and "Neuer Laden GmbH" normalise differently -> separate questions
    assert sorted(q.party_norm for q in qs) == sorted([norm_party("Neuer Laden"), norm_party("Neuer Laden GmbH"),
                                                       norm_party("Anderer")])
    assert all(len(q.examples) >= 1 for q in qs)
    same = open_questions([Classified(t("Laden X"), FLOW, "Uncategorized")] * 3)
    assert len(same) == 1 and len(same[0].examples) == 3


def test_learned_rule_written_and_loaded(tmp_path):
    (tmp_path / "config.toml").write_text('own_names = ["Max"]\n', encoding="utf-8")
    add_learned_rule(tmp_path / "learned.toml", norm_party("Neuer Laden (FFM)"), "Leisure", "Kino")
    cfg = Config.load(tmp_path / "config.toml")
    [k] = classify_all([t("Neuer Laden (FFM) 0815")], cfg)
    assert (k.kind, k.category, k.subcategory) == (FLOW, "Leisure", "Kino")


def test_internal_answer(tmp_path):
    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    add_learned_rule(tmp_path / "learned.toml", norm_party("Mein Sparkonto"), "internal")
    [k] = classify_all([t("Mein Sparkonto")], Config.load(tmp_path / "config.toml"))
    assert k.kind == INTERNAL


def test_config_rules_before_learned(tmp_path):
    (tmp_path / "config.toml").write_text('[[rule]]\nmatch = "laden"\nfield = "counterparty"\ncategory = "Haushalt"\n',
                                         encoding="utf-8")
    add_learned_rule(tmp_path / "learned.toml", norm_party("Laden"), "Leisure")
    [k] = classify_all([t("Laden")], Config.load(tmp_path / "config.toml"))
    assert k.category == "Haushalt"


def test_no_question_for_empty_key():
    items = [Classified(t("—"), FLOW, "Uncategorized"), Classified(t("Иван"), FLOW, "Uncategorized"),
             Classified(t("A1"), FLOW, "Uncategorized")]
    assert open_questions(items) == []


def test_internal_rule_without_keep_transfer(tmp_path):
    add_learned_rule(tmp_path / "g.toml", "meinkonto", "internal")
    add_learned_rule(tmp_path / "g.toml", "laden", "Shopping")
    txt = (tmp_path / "g.toml").read_text()
    assert txt.count("keep_transfer = true") == 1

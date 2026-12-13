from datetime import date

from finanz_sankey.classify import BEWEGUNG, INTERN, Config, Klassifiziert, classify_all
from finanz_sankey.load import Transaction
from finanz_sankey.sync.categorise import add_learned_rule, apply_mapping, learn_mapping, norm_party, open_questions


def t(party, kat="", sub="", betrag=-10.0, d=date(2026, 12, 9)):
    return Transaction(datum=d, betrag=betrag, gegenpartei=party, kategorie=kat, unterkategorie=sub)


def test_norm_party():
    assert norm_party("REWE Markt GmbH") == norm_party("Rewe markt gmbh 123")[:len(norm_party("REWE Markt GmbH"))]
    assert norm_party("Bäckerei Müller & Söhne KG Musterstadt") == "baeckereimuellersoeh"
    assert len(norm_party("x" * 50)) == 20


def test_mapping_threshold_80_percent():
    hist = [t("Rewe", "Essen & Trinken", "Supermarkt")] * 4 + [t("Rewe", "Haushalt")]
    hist += [t("Aral", "Mobilitaet")] * 3 + [t("Aral", "Essen & Trinken")] * 2
    m = learn_mapping(hist)
    assert m[norm_party("Rewe")] == ("Essen & Trinken", "Supermarkt")
    assert norm_party("Aral") not in m


def test_apply_mapping_only_uncategorised():
    m = {norm_party("Rewe"): ("Essen & Trinken", "Supermarkt")}
    items = [Klassifiziert(t("REWE"), BEWEGUNG, "Unkategorisiert"),
             Klassifiziert(t("REWE"), BEWEGUNG, "Haushalt"),
             Klassifiziert(t("REWE"), INTERN, "Umbuchung")]
    out = apply_mapping(items, m)
    assert [(k.kategorie, k.unterkategorie) for k in out] == [
        ("Essen & Trinken", "Supermarkt"), ("Haushalt", ""), ("Umbuchung", "")]
    assert out[0].grund == "gelernt aus Historie"


def test_one_question_per_counterparty():
    items = [Klassifiziert(t("Neuer Laden"), BEWEGUNG, "Unkategorisiert"),
             Klassifiziert(t("Neuer Laden GmbH", d=date(2026, 12, 10)), BEWEGUNG, "Unkategorisiert"),
             Klassifiziert(t("Anderer"), BEWEGUNG, "Unkategorisiert"),
             Klassifiziert(t("Bekannt"), BEWEGUNG, "Haushalt")]
    qs = open_questions(items)
    # "Neuer Laden" and "Neuer Laden GmbH" normalise differently -> separate questions
    assert sorted(q.party_norm for q in qs) == sorted([norm_party("Neuer Laden"), norm_party("Neuer Laden GmbH"),
                                                       norm_party("Anderer")])
    assert all(len(q.beispiele) >= 1 for q in qs)
    same = open_questions([Klassifiziert(t("Laden X"), BEWEGUNG, "Unkategorisiert")] * 3)
    assert len(same) == 1 and len(same[0].beispiele) == 3


def test_learned_rule_written_and_loaded(tmp_path):
    (tmp_path / "config.toml").write_text('eigene_namen = ["Max"]\n', encoding="utf-8")
    add_learned_rule(tmp_path / "gelernt.toml", norm_party("Neuer Laden (FFM)"), "Freizeit", "Kino")
    cfg = Config.load(tmp_path / "config.toml")
    [k] = classify_all([t("Neuer Laden (FFM) 0815")], cfg)
    assert (k.art, k.kategorie, k.unterkategorie) == (BEWEGUNG, "Freizeit", "Kino")


def test_intern_answer(tmp_path):
    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    add_learned_rule(tmp_path / "gelernt.toml", norm_party("Mein Sparkonto"), "intern")
    [k] = classify_all([t("Mein Sparkonto")], Config.load(tmp_path / "config.toml"))
    assert k.art == INTERN


def test_config_rules_before_learned(tmp_path):
    (tmp_path / "config.toml").write_text('[[regel]]\nmatch = "laden"\nfeld = "gegenpartei"\nkategorie = "Haushalt"\n',
                                         encoding="utf-8")
    add_learned_rule(tmp_path / "gelernt.toml", norm_party("Laden"), "Freizeit")
    [k] = classify_all([t("Laden")], Config.load(tmp_path / "config.toml"))
    assert k.kategorie == "Haushalt"


def test_no_question_for_empty_key():
    items = [Klassifiziert(t("—"), BEWEGUNG, "Unkategorisiert"), Klassifiziert(t("Иван"), BEWEGUNG, "Unkategorisiert"),
             Klassifiziert(t("A1"), BEWEGUNG, "Unkategorisiert")]
    assert open_questions(items) == []


def test_intern_rule_without_umbuchung_behalten(tmp_path):
    add_learned_rule(tmp_path / "g.toml", "meinkonto", "intern")
    add_learned_rule(tmp_path / "g.toml", "laden", "Shopping")
    txt = (tmp_path / "g.toml").read_text()
    assert txt.count("umbuchung_behalten = true") == 1

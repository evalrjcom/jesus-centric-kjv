"""Tests for the divine-pronoun stage: he/him of GOD -> HE / HIM, of JESUS -> HE[JESUS] / HIM[JESUS].  Version: 2.10.0"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import divine_pronouns as dp  # noqa: E402
import jesus_centric_kjv_processor as jk  # noqa: E402

BOOKS = ("Ge", "Ex", "1Ki", "2Ki", "Ps", "Isa", "Mt", "Lu", "Joh", "Ac", "Eph", "Heb", "1Jo", "Le", "Nu", "Zep", "1Co", "Ro", "Mr", "Re", "1Pe", "2Pe", "Col", "Php", "2Ti", "Jer", "De", "Eze", "Pr", "Job", "Mic", "Mal", "Da", "Zec", "Jos", "1Sa", "2Sa", "1Ch", "2Ch", "La", "Ho", "Joe", "Am", "Na", "Ec", "2Co", "2Th")   # v1.5.1: + 1Ki Lu Ac   # CHANGED v1.4.2: + Ex 2Ki Eph 1Jo


@pytest.fixture(scope="module")
def run():
    """Process a few whole books like the real pipeline (common words come from the whole Bible)."""
    verses, _ = jk.load_pce()
    common = dp.common_words(jk.render_text(v["text"]) for v in verses)
    items = []
    for v in verses:
        if v["abbr"] not in BOOKS:
            continue
        ref = f"{v['abbr']} {v['chapter']}:{v['verse']}"
        line = jk.process_line(f"{v['chapter']}:{v['verse']}: {jk.render_text(v['text'])}", ref)
        items.append((ref, v["abbr"], line.partition(": ")[2], jk.render_text(v["text"])))
    overrides = [o for o in jk.PRONOUN_OVERRIDES if o["ref"].split()[0] in BOOKS]
    texts, decisions = jk.mark_divine_pronouns(items, overrides=overrides, common=common)
    by_ref = {ref: t for (ref, _, _, _), t in zip(items, texts)}
    return by_ref, decisions


def test_genesis_1_27_god_marked_man_not(run):
    t, _ = run
    # CHANGED v1.4.0: GOD -> HE without [JESUS]
    assert "in the image of GOD created HE him; male and female created HE them." in t["Ge 1:27"]


def test_genesis_1_5_god_no_marker(run):
    t, _ = run
    assert "and the darkness HE called Night" in t["Ge 1:5"]


def test_john_1_3_by_him(run):
    t, _ = run
    # the Word: the antecedent the heuristic finds is GOD (1:2), so divine_pronouns.tsv marks it `include`
    assert t["Joh 1:3"].startswith("All things were made by HIM[JESUS]; and without HIM[JESUS] was not")
    assert t["Joh 1:8"].startswith("He was not that Light")              # John the Baptist (`exclude`)
    assert t["Joh 1:18"].endswith("HE[JESUS] has declared HIM.")          # the Son; HIM = the Father (`divine`)


def test_psalm_23_shepherd(run):
    t, _ = run
    assert t["Ps 23:2"].startswith("HE makes me to lie down")
    assert "[JESUS]" not in t["Ps 23:2"]


def test_spirit_of_truth_apposition(run):
    t, _ = run
    assert t["Joh 16:13"].startswith("However when HE, the Spirit of truth, is come, HE will guide")   # Holy Spirit


def test_humans_stay_lowercase(run):
    t, _ = run
    assert t["Ge 4:8"].endswith("rose up against Abel his brother, and slew him.")
    assert "lest any finding him should kill him." in t["Ge 4:15"]
    assert t["Mt 8:4"].startswith("And JESUS says to him, See")         # him = the leper
    assert "[JESUS]" not in t["Ge 4:17"]                                 # Cain built a city


def test_jesus_in_the_gospels(run):
    t, _ = run
    assert "JESUS stretched forth HIS[JESUS] hand, and caught him" in t["Mt 14:31"]   # his = JESUS, him = Peter
    assert t["Joh 8:20"].startswith("These words spoke JESUS in the treasury, as HE[JESUS] taught")


def test_overrides_applied(run):
    t, _ = run
    assert "then would he not afterward" in t["Heb 4:8"]                # JESUS = Joshua here
    assert t["Isa 53:5"].startswith("But HE[JESUS] was wounded for our transgressions")


def test_no_double_or_lowercase_markers(run):
    t, _ = run
    for ref, text in t.items():
        assert "[JESUS][JESUS]" not in text, ref
        assert "he[JESUS]" not in text and "him[JESUS]" not in text, ref


def test_swaps_still_apply(run):
    t, _ = run
    assert "for HE has done marvellous things" in t["Ps 98:1"]


def test_resolver_capitalizes_existing_type_marker():
    r = dp.Resolver(set())
    new, ds = r.verse("1Ch 17:14", "1Ch", "But I will settle him[JESUS] in my house", False)
    assert new == "But I will settle HIM[JESUS] in my house"
    assert ds[0]["already"] and ds[0]["status"] == "include" and ds[0]["marked"]


def test_decisions_have_referent_and_confidence(run):
    _, ds = run
    changed = [d for d in ds if d["status"] == "include" and not d["already"]]
    assert changed and all(d["confidence"] in ("high", "medium") for d in changed)
    assert {d["referent"] for d in changed} >= {"God", "Jesus", "Holy Spirit"}


def test_default_overrides_load():
    entries = dp.load_overrides(jk.DEFAULT_PRONOUNS_PATH, jk.BOOK_INDEX)
    assert entries == jk.PRONOUN_OVERRIDES and entries
    assert {e["action"] for e in entries} <= {"include", "divine", "exclude"}


@pytest.mark.parametrize("row, msg", [
    ("Ps 23:2\tshe\t1\tinclude", "word must be"),
    ("Ps 23:2\the\tx\tinclude", "occurrence must be a number"),
    ("Ps 23:2\the\t1\tmaybe", "action must be"),
    ("Xx 1:1\the\t1\tinclude", "bad ref"),
    ("Ps 23:2\the\t1", "expected 4 or 5"),
])
def test_bad_override_rows(tmp_path, row, msg):
    p = tmp_path / "o.tsv"
    p.write_text("# c\n" + row + "\n", encoding="utf-8")
    with pytest.raises(dp.OverridesError, match=msg):
        dp.load_overrides(p, jk.BOOK_INDEX)


def test_unmatched_override_fails():
    items = [("Ps 23:1", "Ps", "The LORD is my shepherd; I shall not want.", None)]
    bad = [{"ref": "Ps 23:1", "word": "he", "occurrence": 1, "action": "include", "note": "", "line": 3}]
    with pytest.raises(dp.OverridesError, match="no matching he/him"):
        jk.mark_divine_pronouns(items, overrides=bad)


def test_review_files(tmp_path, run):
    _, ds = run
    md, csv = dp.write_review(ds, tmp_path / "rev", [b[0] for b in jk.BOOKS])
    assert "## By referent" in md.read_text(encoding="utf-8")
    assert csv.read_text(encoding="utf-8").startswith("ref,word,occurrence,status")


# ---- v1.4.0: HE / HIM, and [JESUS] only for JESUS ---------------------------------------------------
def test_marker_only_for_jesus_referents(run):
    _, ds = run
    inc = [d for d in ds if d["status"] == "include" and not d["already"]]
    for d in inc:
        if d["reason"].startswith("override"):
            continue
        if d["referent"] in ("God", "Holy Spirit"):
            assert not d["marked"], d
        if d["referent"] == "Jesus":
            assert d["marked"], d


def test_no_titlecase_divine_pronouns(run):
    t, _ = run
    for ref, text in t.items():
        assert "He[JESUS]" not in text and "Him[JESUS]" not in text, ref


def test_mark_all_restores_markers():
    items = [("Ge 1:5", "Ge", "And GOD called the light day, and the darkness he called night.", None)]
    assert jk.mark_divine_pronouns(items, overrides=[], mark="jesus")[0][0].endswith("darkness HE called night.")
    assert jk.mark_divine_pronouns(items, overrides=[], mark="all")[0][0].endswith("darkness HE[JESUS] called night.")
    with pytest.raises(ValueError, match="mark must be"):
        dp.Resolver(set(), mark="some")


@pytest.mark.parametrize("action, expect", [("include", "HE[JESUS] called"), ("divine", "HE called"),
                                            ("exclude", "he called")])
def test_override_actions(action, expect):
    items = [("Ge 1:5", "Ge", "And GOD called the light day, and the darkness he called night.", None)]
    ov = [{"ref": "Ge 1:5", "word": "he", "occurrence": 1, "action": action, "note": "", "line": 1}]
    assert expect in jk.mark_divine_pronouns(items, overrides=ov)[0][0]


def test_divine_override_keeps_types_marker():
    r = dp.Resolver(set(), dp.index_overrides(
        [{"ref": "1Ch 17:14", "word": "him", "occurrence": 1, "action": "divine", "note": "", "line": 1}]))
    new, _ = r.verse("1Ch 17:14", "1Ch", "But I will settle him[JESUS] in my house", False)
    assert new == "But I will settle HIM[JESUS] in my house"   # jesus_types.tsv marker is not removed


def test_cli_pronoun_mark_flag(tmp_path):
    src = tmp_path / "in.txt"
    src.write_text("GENESIS\n1:5: And God called the light day, and the darkness he called night.\n", encoding="utf-8")
    out = tmp_path / "out.txt"
    jk.main([str(src), str(out)])
    assert "darkness HE called" in out.read_text(encoding="utf-8")
    jk.main([str(src), str(out), "--pronoun-mark", "all"])
    assert "darkness HE[JESUS] called" in out.read_text(encoding="utf-8")
    jk.PRONOUN_MARK = "jesus"


# ---- v1.4.2: a divine name in a subordinate / relative clause is not the next sentence's 'he' ------------
def test_serpent_not_god(run):
    t, _ = run
    assert "which the LORD GOD had made. And he said to the woman" in t["Ge 3:1"]


def test_main_subject_rule_keeps_real_antecedents(run):
    t, _ = run
    assert "the LORD hearkened to him: for HE saw the oppression" in t["2Ki 13:4"]
    assert "and HE[JESUS] is the saviour of the body" in t["Eph 5:23"]
    assert "? He is antichrist" in t["1Jo 2:22"]          # the liar, not CHRIST
    assert "and he lifted up the rod" in t["Ex 7:20"]      # Aaron (override)


# ---- v1.5.1: inverted subject "Then saith JESUS unto him" ----------------------------------------------
def test_inverted_subject_him_is_someone_else(run):
    t, _ = run
    assert t["Mt 4:10"].startswith("Then says JESUS to him, Get you hence, Satan")
    assert t["Mt 26:52"].startswith("Then said JESUS to him, Put up again")         # Peter
    assert t["Joh 4:48"].startswith("Then said JESUS to him, Except you see")       # the nobleman
    assert t["Ac 7:33"].startswith("Then said the LORD to him, Put off")            # Moses


def test_inversion_rule_limits(run):
    t, _ = run
    assert "the mother of JESUS says to HIM[JESUS]" in t["Joh 2:3"]                # JESUS is the object here
    assert "And he said, Thus says the LORD" in t["1Ki 20:14"]                      # LORD inside a speech
    assert "whom also HE[JESUS] named apostles" in t["Lu 6:13"]


def test_his_and_himself_capitalized(run):
    t, _ = run
    assert "JESUS HIMSELF[JESUS] baptized not, but HIS[JESUS] disciples" in t["Joh 4:2"]
    assert "life in HIMSELF; so has HE given to the Son to have life in HIMSELF[JESUS]" in t["Joh 5:26"]
    assert "he received his sight, and followed HIM[JESUS]" in t["Lu 18:43"]   # the healed man's sight stays lowercase


def test_pronoun_forms_option():
    r = dp.Resolver(set(), forms=("he", "him"))
    new, _ = r.verse("Joh 20:20", "Joh", "And when he had so said, he shewed them his hands", False)
    assert " his hands" in new


def test_overrides_accept_his_and_himself(tmp_path):
    f = tmp_path / "o.tsv"
    f.write_text("Mt 5:1\this\t1\tinclude\nMt 5:1\thimself\t1\tdivine\n", encoding="utf-8")
    assert len(dp.load_overrides(str(f))) == 2
    f.write_text("Mt 5:1\tthem\t1\tinclude\n", encoding="utf-8")
    with pytest.raises(dp.OverridesError, match="word must be one of"):
        dp.load_overrides(str(f))


# ---- v1.6.1: possessives that belong to a creature or an indefinite person -------------------------
def test_creature_and_every_x_possessives_stay_lowercase(run):
    t, _ = run
    assert "every winged fowl after his kind" in t["Ge 1:21"]
    assert "to every seed his own body" in t["1Co 15:38"]
    assert "every thing upon his day" in t["Le 23:37"]
    assert "HIS strength" not in t["Ps 52:7"] and "his strength" in t["Ps 52:7"]
    assert "HIS buckets" not in t["Nu 24:7"]
    assert "his servants you are" in t["Ro 6:16"]


def test_every_x_his_still_allows_divine_his(run):
    t, _ = run
    assert "every morning does HE bring HIS judgment" in t["Zep 3:5"]


def test_download_redirect_to_non_http_is_refused():
    import urllib.error
    import urllib.request
    import jesus_centric_kjv_processor as proc
    h = proc._HttpsOnlyRedirect()
    req = urllib.request.Request("https://example.com/a")
    with pytest.raises(urllib.error.URLError):
        h.redirect_request(req, None, 302, "Found", {}, "ftp://example.com/x")


# ---- v1.7.0: Gospel recall ------------------------------------------------------------------------
def test_place_names_do_not_break_the_gospel_chain(run):
    t, _ = run
    assert "And seeing the multitudes, HE[JESUS] went up into a mountain" in t["Mt 5:1"]
    assert "HIS[JESUS] disciples came to him" in t["Mt 5:1"]
    assert "and they brought to HIM[JESUS] all sick people" in t["Mt 4:24"]


def test_place_names_rule_is_new_testament_only(run):
    t, _ = run
    assert "But his wife looked back from behind him" in t["Ge 19:26"]   # Lot's wife
    assert "HE said" not in t["2Ki 2:6"]   # Elisha, not the LORD


def test_override_include_passes_jesus_to_following_pronouns(run):
    t, _ = run
    assert "HE[JESUS] left them, and went out of the city into Bethany; and HE[JESUS] lodged there" in t["Mt 21:17"]
    assert "HE[JESUS] constrained HIS[JESUS] disciples" in t["Mr 6:45"]


# ---- v1.8.0: Acts review ---------------------------------------------------------------------------
def test_acts_review(run):
    t, _ = run
    assert "when HE[JESUS] had spoken these things, while they beheld, HE[JESUS] was taken up" in t["Ac 1:9"]
    assert "HE has appointed a day" in t["Ac 17:31"] and "raised HIM[JESUS] from the dead" in t["Ac 17:31"]
    assert "as though HE needed any thing" in t["Ac 17:25"]        # GOD the Creator, not JESUS
    assert "HE[JESUS]" not in t["Ac 9:43"]                          # Peter tarried in Joppa
    assert "HE[JESUS]" not in t["Ac 20:36"]                         # Paul kneeled down
    assert "said to him, You see, brother" in t["Ac 21:20"]         # Paul, not JESUS
    assert "HIS Son JESUS" in t["Ac 3:13"] and "denied HIM[JESUS]" in t["Ac 3:13"]


# ---- v1.9.0: Epistles and Revelation review ---------------------------------------------------------
def test_epistles_and_revelation_review(run):
    t, _ = run
    assert "HE has chosen us in HIM[JESUS] before the foundation of the world, that we should be holy and without blame before HIM in love" in t["Eph 1:4"]
    assert "to HIMSELF, according to the good pleasure of HIS will" in t["Eph 1:5"]          # the Father
    assert "HE[JESUS] might sanctify the people with HIS[JESUS] own blood" in t["Heb 13:12"]
    assert "HIS[JESUS]" not in t["Php 2:30"] and "HE[JESUS]" not in t["Php 2:30"]            # Epaphroditus
    assert "HE[JESUS]" not in t["Re 22:1"]                                                    # the angel
    assert "HIS[JESUS] mouth went a sharp twoedged sword" in t["Re 1:16"]
    assert "HIS[JESUS] divine power" in t["2Pe 1:3"]
    assert "who has made both one" in t["Eph 2:14"]


# ---- v2.0.0: Old Testament precision -----------------------------------------------------------------
def test_he_goats_are_not_a_pronoun(run):
    t, _ = run
    assert "like rams with he goats" in t["Jer 51:40"]
    r = dp.Resolver(set())
    new, _ = r.verse("Ge 32:14", "Ge", "Two hundred she goats, and twenty he goats, two hundred ewes", False)
    assert "he goats" in new and "HE" not in new


def test_he_bear_long_is_still_a_pronoun_in_luke(run):
    t, _ = run
    assert "though HE bear long with them" in t["Lu 18:7"]   # 'bear' must not be read as an animal


def test_ot_divine_name_one_verse_back_does_not_decide_alone(run):
    t, _ = run
    assert "HE" not in t["Le 23:29"].replace("THE", "")                  # a soul cut off from his people
    assert "after he had eaten bread" in t["1Ki 13:23"]                   # the old prophet saddled the ass
    assert "bone to his bone" in t["Eze 37:7"]
    assert "HE[JESUS]" not in t["Nu 11:34"] and "HE called the name" not in t["Nu 11:34"]


def test_psalms_and_job_keep_poetic_chains(run):
    t, _ = run
    assert "HE restores my soul: HE leads me in the paths of righteousness for HIS name’s sake" in t["Ps 23:3"]
    assert "HE weakened my strength in the way; HE shortened my days" in t["Ps 102:23"]
    assert "his own soul" in t["Ps 22:29"] and "HIS own soul" not in t["Ps 22:29"]


# ---- v2.1.0: Messianic and prophetic passages ---------------------------------------------------------
def test_messianic_passages(run):
    t, _ = run
    assert "HE[JESUS] trusted on the LORD that HE would deliver HIM[JESUS]" in t["Ps 22:8"]     # the LORD vs the Sufferer
    assert "HE[JESUS] shall judge among the heathen, HE[JESUS] shall fill the places" in t["Ps 110:6"]
    assert "HE[JESUS] shall stand and feed in the strength of the LORD" in t["Mic 5:4"]
    assert "who may abide the day of HIS[JESUS] coming" in t["Mal 3:2"]
    assert "given HIM[JESUS] dominion" in t["Da 7:14"]
    assert "HE[JESUS]" not in t["Eze 37:3"] and "HE said" in t["Eze 37:3"]                      # the LORD speaks to Ezekiel
    assert "HE has laid siege against us" in t["Mic 5:1"]


# ---- v2.2.0: Psalms review ----------------------------------------------------------------------------
def test_psalms_review(run):
    t, _ = run
    assert "HE bowed the heavens also" in t["Ps 18:9"]
    assert "HE[JESUS]" not in t["Ps 18:9"]
    assert "Praise HIM upon the loud cymbals" in t["Ps 150:5"]
    assert "the sun knows his going down" in t["Ps 104:19"]          # the sun's, not the LORD's


# ---- v2.3.0: Job and prophets review ------------------------------------------------------------------
def test_job_and_prophets_review(run):
    t, _ = run
    assert "HE stretches out the north" in t["Job 26:7"]
    assert "Though HE slay me" in t["Job 13:15"]
    assert "Seek you the LORD while HE may be found" in t["Isa 55:6"]
    assert "HE[JESUS]" not in t["Job 26:7"]
    assert "HE has made the earth by HIS power" in t["Jer 51:15"]
    assert "he eats grass as an ox" in t["Job 40:15"]       # behemoth, not GOD


# ---- v2.4.0: Pentateuch review ------------------------------------------------------------------------
def test_pentateuch_review(run):
    t, _ = run
    assert "made HE man" in t["Ge 9:6"] and "shall his blood be shed" in t["Ge 9:6"]   # man's blood stays lowercase
    assert "HE is the Rock, HIS work is perfect" in t["De 32:4"]
    assert "HE[JESUS]" not in t["De 32:4"]
    assert "as he is able" in t["De 16:17"] and "which HE has given you" in t["De 16:17"]



# ---- v2.5.0: historical books review (precision first: most "he" here is a man) -----------------------
def test_historical_books_review(run):
    t, _ = run
    assert "HE is an holy GOD; HE is a jealous GOD" in t["Jos 24:19"]
    assert "HE raises up the poor" in t["1Sa 2:8"] or "He raises up the poor" in t["1Sa 2:8"]
    assert "HIS way is perfect" in t["2Sa 22:31"]
    assert "when he humbled himself" in t["2Ch 12:12"] and "that HE would not destroy" in t["2Ch 12:12"]  # Rehoboam humbles himself
    assert "For he clung to the LORD" in t["2Ki 18:6"] and "following HIM" in t["2Ki 18:6"]               # Hezekiah clung


# ---- v2.6.0: Proverbs, Ecclesiastes, Lamentations and the minor prophets -------------------------------
def test_wisdom_and_minor_prophets_review(run):
    t, _ = run
    assert "HE turns it whithersoever HE will" in t["Pr 21:1"]
    assert "the ways of man are before the eyes of the LORD, and HE ponders all his goings" in t["Pr 5:21"]   # 'his goings' = man's
    assert "wait for HIM" in t["La 3:25"] and "seeks HIM" in t["La 3:25"]
    assert "HE has given you the former rain" in t["Joe 2:23"]
    assert "HE[JESUS]" not in t["Pr 21:1"]


# ---- v2.7.0: golden verses ------------------------------------------------------------------------------
def test_golden_verses_do_not_drift(run):
    """Pins heuristic output (verses with no override) so a rule change cannot silently flip a pronoun."""
    t, _ = run
    import pathlib
    drift = []
    for line in pathlib.Path(__file__).with_name("golden_pronouns.tsv").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        ref, want = line.split("\t", 1)
        if t.get(ref) != want:
            drift.append(f"{ref}\n  want: {want}\n  got:  {t.get(ref)}")
    assert not drift, "golden verses changed:\n" + "\n".join(drift[:5])


# ---- v2.9.0: audit of the [JESUS] marks (chained "he" must not jump to Jesus from someone else) --------
def test_jesus_marks_audit(run):
    t, _ = run
    assert "HE[JESUS]" not in t["Mt 9:7"] and "he arose" in t["Mt 9:7"]                    # the paralytic
    assert "HE[JESUS]" not in t["Lu 5:25"]                                                 # the healed man
    assert "HIS[JESUS]" not in t["Lu 3:18"] and "HE[JESUS]" not in t["Lu 3:18"]            # John the Baptist
    assert "which he has" in t["Mr 4:25"]                                                   # a man in the saying
    assert "they that bare him stood still" in t["Lu 7:14"] and "HE[JESUS] said, Young man" in t["Lu 7:14"]
    assert "he had heard many things" in t["Lu 23:8"] and "he hoped" in t["Lu 23:8"]       # Herod
    assert "he had preached boldly" in t["Ac 9:27"] and "HE[JESUS] had spoken to him" in t["Ac 9:27"]   # Saul vs the Lord
    assert "HE[JESUS] said to him, Follow me" in t["Lu 5:27"] or "HE[JESUS] said" in t["Lu 5:27"]


# ---- v2.9.1: second audit pass over the Acts-Revelation [JESUS] marks -----------------------------------
def test_epistle_marks_audit(run):
    t, _ = run
    assert "righteousness of GOD in HIM[JESUS]" in t["2Co 5:21"]
    assert "raised HIM[JESUS] from the dead" in t["Col 2:12"]
    assert "has HE quickened together with HIM[JESUS]" in t["Col 2:13"]            # GOD quickened, together with Christ
    assert "HIS promise" in t["2Pe 3:9"] and "HIS[JESUS] promise" not in t["2Pe 3:9"]
    assert "when HE[JESUS] shall appear" in t["1Jo 3:2"]


# ---- v2.10.0: "why" file for the viewer ---------------------------------------------------------------
def test_build_why_matches_capitalized_pronouns(run):
    t, decisions = run
    why = dp.build_why(decisions, {r: x for r, x in t.items() if r in ("Ge 1:5", "Joh 1:3", "Ge 1:1")})
    assert "GOD" in why["Ge 1:5"][0] or "God" in why["Ge 1:5"][0]
    assert why["Joh 1:3"][0].startswith("Jesus")
    assert "Ge 1:1" not in why                                  # no pronoun, no entry
    # one entry per capitalized pronoun, in text order
    import re
    for ref, reasons in why.items():
        assert len(reasons) == len(re.findall(r"\b(?:HE(?!\.\s+[A-Z])|HIM|HIS|HIMSELF)\b", t[ref]))


def test_processor_writes_and_skips_why_file(tmp_path):
    src = ROOT / "docs" / "TEXT-PCE.txt"
    out = tmp_path / "o.txt"
    jk.process_pce(src, out, pronoun_why_json=tmp_path / "why.json")
    import json
    data = json.loads((tmp_path / "why.json").read_text(encoding="utf-8"))
    assert data["version"] == 1 and "GENESIS" in data["books"] and "1:5" in data["books"]["GENESIS"]
    out2 = tmp_path / "o2.txt"
    jk.process_pce(src, out2)                                    # default: no file requested
    assert not (tmp_path / "pronoun_why.json").exists()

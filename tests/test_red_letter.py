"""Tests for the words of JESUS (red letter): red_letter.tsv -> docs/red_letter.json.  Version: 2.10.0"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import jesus_centric_kjv_processor as jk  # noqa: E402
import red_letter as rl  # noqa: E402
import build_red_letter as brl  # noqa: E402


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Run the full PCE pipeline once; return (red_letter.json dict, {ref: processed text})."""
    out = tmp_path_factory.mktemp("rl") / "out.txt"
    jk.main(["--source", str(jk.DEFAULT_PCE_PATH), str(out)])
    data = json.loads(out.with_name("red_letter.json").read_text(encoding="utf-8"))
    texts, header = {}, None
    by_header = {h: a for a, _, h in jk.BOOKS}
    for line in out.read_text(encoding="utf-8").splitlines():
        if line in by_header:
            header = line
            continue
        c, v, rest = line.split(":", 2)
        texts[(header, f"{c}:{v}")] = rest[1:]
    return data, texts


def _quote(data, texts, header, cv):
    text = texts[(header, cv)]
    return " | ".join(("“" if o else "") + text[s:e] + ("”" if c else "") for s, e, o, c in data["books"][header][cv])


# ---- the data file -----------------------------------------------------------------------------------
def test_tsv_loads_and_covers_the_gospels():
    spans = rl.load(rl_path := ROOT / "red_letter.tsv")
    assert rl_path.read_text(encoding="utf-8").startswith("# Words of JESUS")
    assert len(spans) > 1900
    assert {ref.split()[0] for ref in spans} >= {"Mt", "Mr", "Lu", "Joh", "Ac", "Re"}
    assert not any(ref.split()[0] in {a for a, _, _ in jk.BOOKS[:39]} for ref in spans)   # none in the OT


@pytest.mark.parametrize("row, msg", [
    ("Mt 5:3\t1", "3 tab-separated"),
    ("Mt 5:3\tx\t4", "whole numbers"),
    ("Mt 5:3\t5\t4", "whole numbers"),
    ("Mt 5:3\t0\t4", "whole numbers"),
    ("Xx 1:1\t1\t2", "unknown verse"),
])
def test_bad_rows_rejected(tmp_path, row, msg):
    f = tmp_path / "r.tsv"
    f.write_text("# c\n" + row + "\n", encoding="utf-8")
    with pytest.raises(rl.RedLetterError, match=msg):
        rl.load(f, {"Mt 5:3"})


def test_overlap_rejected(tmp_path):
    f = tmp_path / "r.tsv"
    f.write_text("Mt 5:3\t1\t5\nMt 5:3\t5\t8\n", encoding="utf-8")
    with pytest.raises(rl.RedLetterError, match="overlaps line 1"):
        rl.load(f)


def test_span_past_end_rejected():
    with pytest.raises(rl.RedLetterError, match="past the end"):
        rl.map_spans("Jesus wept.", "JESUS wept.", [(1, 3)])


def test_missing_file_is_empty(tmp_path):
    assert rl.load(tmp_path / "none.tsv") == {}


# ---- mapping onto the processed text -----------------------------------------------------------------
def test_swap_changing_word_count_keeps_the_span():
    raw = "And he said unto them, Depart thence, and go."
    new = "And he said to them, Depart from there, and go."
    (s, e), = rl.map_spans(raw, new, [(6, 9)])
    assert new[s:e] == "Depart from there, and go."


def test_markers_and_italic_tags_ignored():
    raw = "He said, I am the bread of life."
    new = "HE[JESUS] said, I <i>am</i> the bread of life."
    (s, e), = rl.map_spans(raw, new, [(3, 8)])
    assert "HE[JESUS] said, I am the bread of life."[s:e] == "I am the bread of life."


def test_open_close_within_a_chapter():
    items = [("Mt 5:47", "a b", "a b"), ("Mt 5:48", "c d", "c d"), ("Mt 6:1", "e f", "e f"), ("Mt 6:2", "g h", "g h")]
    spans = {"Mt 5:47": [(1, 2)], "Mt 5:48": [(1, 2)], "Mt 6:1": [(1, 2)], "Mt 6:2": [(2, 2)]}
    v = rl.build_json(items, spans)["verses"]
    assert v["Mt 5:47"] == [[0, 3, True, False]]   # runs on into 5:48
    assert v["Mt 5:48"] == [[0, 3, False, True]]   # last verse of the chapter closes
    assert v["Mt 6:1"] == [[0, 3, True, True]]     # new chapter opens; 6:2 starts at word 2, so 6:1 closes
    assert v["Mt 6:2"] == [[2, 3, True, True]]


# ---- the real build -----------------------------------------------------------------------------------
def test_john_3_3(built):
    data, texts = built
    assert _quote(data, texts, "JOHN", "3:3") == ("“Truly, truly, I say to you, Except a man be born again, he cannot "
                                                  "see the kingdom of GOD.”")


def test_sermon_on_the_mount_is_one_speech(built):
    data, texts = built
    assert _quote(data, texts, "MATTHEW", "5:3").startswith("“Blessed are the poor in spirit")
    assert not _quote(data, texts, "MATTHEW", "5:3").endswith("”")
    assert _quote(data, texts, "MATTHEW", "5:4") == "Blessed are they that mourn: for they shall be comforted."
    assert _quote(data, texts, "MATTHEW", "7:27").endswith("great was the fall of it.”")
    assert "7:29" not in data["books"]["MATTHEW"]         # the narrator


def test_several_speeches_in_one_verse(built):
    data, texts = built
    assert _quote(data, texts, "MARK", "5:41") == "“Talitha cumi;” | “Damsel,” | “arise.”"


def test_narration_is_not_red(built):
    data, texts = built
    assert "11:35" not in data["books"]["JOHN"]           # "JESUS wept." is narration
    assert _quote(data, texts, "LUKE", "23:34") == "“Father, forgive them; for they know not what they do.”"


def test_every_span_is_inside_its_verse(built):
    data, texts = built
    for header, verses in data["books"].items():
        for cv, rows in verses.items():
            text, last = texts[(header, cv)], 0
            for s, e, o, c in rows:
                assert last <= s < e <= len(text), (header, cv)
                assert text[s].isalnum() or text[s] in "“‘(", (header, cv, text[s:e])
                last = e


def test_no_red_letter_flag(tmp_path):
    out = tmp_path / "out.txt"
    jk.main(["--source", str(jk.DEFAULT_PCE_PATH), str(out), "--no-red-letter", "--no-divine-pronouns"])
    assert not out.with_name("red_letter.json").exists()


def test_bad_tsv_fails_before_writing(tmp_path):
    bad = tmp_path / "bad.tsv"
    bad.write_text("Joh 11:35\t1\t9\n", encoding="utf-8")      # "Jesus wept." has 2 words
    out = tmp_path / "out.txt"
    with pytest.raises(SystemExit):
        jk.main(["--source", str(jk.DEFAULT_PCE_PATH), str(out), "--red-letter", str(bad), "--no-divine-pronouns"])
    assert not out.exists() and not out.with_name("red_letter.json").exists()


# ---- the OSIS builder ----------------------------------------------------------------------------------
OSIS = ('<osis><verse osisID="John.11.35" sID="a" n="35" />Jesus wept.<verse eID="a" />'
        '<verse osisID="John.11.43" sID="b" n="43" />And when he thus had spoken, he cried with a loud voice, '
        '<q who="Jesus" sID="c" marker="" />Lazarus, come <transChange type="added">forth</transChange>.'
        '<q eID="c" /><note>n</note><verse eID="b" /></osis>')


def test_parse_osis():
    v = brl.parse_osis(OSIS)
    assert list(v) == ["Joh 11:43"]                       # only verses with words of JESUS
    words = v["Joh 11:43"]
    assert [w for w, j in words if j] == ["Lazarus,", "come", "forth."]
    assert "n" not in [w for w, _ in words]               # notes dropped


def test_spans_for_aligns_with_pce():
    pce = "And when he thus had spoken, he cried with a loud voice, Lazarus, come forth."
    assert brl.spans_for(brl.parse_osis(OSIS)["Joh 11:43"], pce) == [(13, 15)]

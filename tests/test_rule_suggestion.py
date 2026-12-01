"""Tests for tools/suggestion_to_rule.py (issue form -> TSV row -> PR body).  Version: 1.2.0"""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import jesus_centric_kjv_processor as jk  # noqa: E402
import suggestion_to_rule as sr  # noqa: E402

FORM = ROOT / ".github" / "ISSUE_TEMPLATE" / "rule-suggestion.yml"
LABEL_RE = re.compile(r'label: "?([^"\n]+)"?')
FENCE = "`" * 3


def form_labels():
    return LABEL_RE.findall(FORM.read_text(encoding="utf-8"))


def body(**f):
    """Render fields the way GitHub renders a submitted issue form ('### Label' + value)."""
    by_lower = {label.lower(): label for label in form_labels()}
    out = []
    for label_lower, key in sr.FIELDS.items():
        out += [f"### {by_lower[label_lower]}", "", f.get(key) or "_No response_", ""]
    return "\n".join(out)


@pytest.fixture
def repo_copy(tmp_path, monkeypatch):
    """Point the tool at copies of the three TSVs so tests never edit the real files."""
    for name in ("swaps.tsv", "jesus_types.tsv", "divine_pronouns.tsv"):
        (tmp_path / name).write_bytes((ROOT / name).read_bytes())
    monkeypatch.setattr(sr, "ROOT", tmp_path)
    return tmp_path


def test_form_labels_match_parser():
    assert set(sr.FIELDS) <= {label.lower() for label in form_labels()}


def test_parse_form_handles_no_response_and_crlf():
    raw = body(rule_type="Word swap (swaps.tsv)", old="wist", new="knew", reason="x").replace("\n", "\r\n")
    f = sr.parse_issue_form(raw)
    assert f["old"] == "wist" and f["ref"] == ""


@pytest.mark.parametrize("text,ref", [("John 3:16", "Joh 3:16"), ("joh 3:16", "Joh 3:16"), ("Psalm 23:2", "Ps 23:2"),
                                      ("First Samuel 3:4", "1Sa 3:4"), ("1 Samuel 3:4", "1Sa 3:4"),
                                      ("The Song of Solomon 2:1", "Song 2:1"), ("Revelation 5 : 6", "Re 5:6")])
def test_parse_ref(text, ref):
    assert sr.parse_ref(text) == ref


@pytest.mark.parametrize("text", ["John 3", "Nope 1:1", "John 3:16-18", ""])
def test_parse_ref_rejects(text):
    with pytest.raises(sr.SuggestionError):
        sr.parse_ref(text)


@pytest.mark.parametrize("value", ["a\tb", "#x", "x" * 81])
def test_fields_cannot_inject_rows(value):
    with pytest.raises(sr.SuggestionError):
        sr.build_row(sr.parse_issue_form(body(rule_type="Word swap (swaps.tsv)", old=value, new="y", reason="r")))


def test_multiline_field_cannot_inject_rows():
    f = sr.parse_issue_form(body(rule_type="Word swap (swaps.tsv)", old="wist", new="knew", reason="r"))
    f["new"] = "knew\nevil\tgood"
    with pytest.raises(sr.SuggestionError, match="single line"):
        sr.build_row(f)


# Archaic words in the KJV; the test uses the first one swaps.tsv does not have yet, so it keeps
# working after the bot merges any of them.
CANDIDATES = [("trow", "think"), ("bewray", "betray"), ("chapmen", "traders"), ("wimples", "shawls"),
              ("ambassage", "delegation"), ("ouches", "settings"), ("leasing", "lying")]


def test_swap_row_applied_and_validated(repo_copy, tmp_path):
    have = {k.lower() for k in jk.REPLACEMENTS}
    old, new = next(c for c in CANDIDATES if c[0] not in have)
    (tmp_path / "body.md").write_text(body(rule_type="Word swap (swaps.tsv)", old=old, new=new, reason="archaic"))
    out = tmp_path / "s.json"
    assert sr.main(["apply", "--body-file", str(tmp_path / "body.md"), "--issue", "7", "--out", str(out)]) == 0
    assert (repo_copy / "swaps.tsv").read_text(encoding="utf-8").endswith(f"{old}\t{new}\n")
    s = json.loads(out.read_text())
    assert s["kind"] == "swap" and s["title"].startswith(f"Rule: swap '{old}'")


def test_duplicate_swap_rejected_and_file_untouched(repo_copy, tmp_path):
    before = (repo_copy / "swaps.tsv").read_bytes()
    old, new = next(iter(jk.REPLACEMENTS.items()))
    (tmp_path / "b.md").write_text(body(rule_type="Word swap (swaps.tsv)", old=old.upper(), new=new + "x", reason="r"))
    err = tmp_path / "e.md"
    assert sr.main(["apply", "--body-file", str(tmp_path / "b.md"), "--issue", "1", "--error-out", str(err)]) == 2
    assert (repo_copy / "swaps.tsv").read_bytes() == before
    assert "differs only in case" in err.read_text()


def test_swap_for_word_not_in_bible_rejected():
    rule = sr.build_row(sr.parse_issue_form(body(rule_type="Word swap (swaps.tsv)", old="zzqx", new="y", reason="r")))
    with pytest.raises(sr.SuggestionError, match="does not occur"):
        sr.check_against_text(rule, ROOT / "swaps.tsv")


def test_type_marker_target_checked_in_processed_verse():
    ok = sr.build_row(sr.parse_issue_form(body(rule_type="Jesus-type marker (jesus_types.tsv)", ref="John 10:11",
                                               target="good shepherd", match="strong", theme="The Good Shepherd",
                                               reason="r")))
    assert ok["row"] == "Joh 10:11\tgood shepherd\t1\tstrong\tThe Good Shepherd"
    sr.check_against_text(ok, ROOT / "jesus_types.tsv")
    bad = dict(ok, fields=dict(ok["fields"], target="giraffe"))
    with pytest.raises(sr.SuggestionError, match="not in the processed text"):
        sr.check_against_text(bad, ROOT / "jesus_types.tsv")


def test_pronoun_occurrence_must_exist():
    rule = sr.build_row(sr.parse_issue_form(body(rule_type="Divine pronoun override (divine_pronouns.tsv)",
                                                 ref="Ps 23:2", pronoun="he", occurrence="9", action="include",
                                                 reason="r")))
    with pytest.raises(sr.SuggestionError, match="occurrence 9 does not exist"):
        sr.check_against_text(rule, ROOT / "divine_pronouns.tsv")


def test_missing_reason_rejected():
    with pytest.raises(sr.SuggestionError, match="Reason"):
        sr.build_row(sr.parse_issue_form(body(rule_type="Word swap (swaps.tsv)", old="wist", new="knew")))


def test_pr_body_diff_and_escaping(tmp_path):
    old, new = tmp_path / "o.txt", tmp_path / "n.txt"
    old.write_text("JOHN\n1:1: a\n1:2: b\n")
    new.write_text("JOHN\n1:1: a\n1:2: b " + FENCE + "x\n")
    summary = {"file": "swaps.tsv", "issue": 3, "author": "u", "row": "a\tb", "notes": [],
               "fields": {"old": "a|`b", "new": "c"}, "title": "t"}
    (tmp_path / "s.json").write_text(json.dumps(summary))
    sr.main(["diff", "--old", str(old), "--new", str(new), "--summary", str(tmp_path / "s.json"),
             "--out", str(tmp_path / "pr.md")])
    md = (tmp_path / "pr.md").read_text()
    assert "1 verse(s) changed" in md and "**John 1:2**" in md
    assert "a\\|'b" in md and "b '''x" in md and "Closes #3" in md

"""Tests for tools/suggestion_to_rule.py (issue form -> TSV row -> PR body).  Version: 2.10.0"""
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
    assert "Action: Change" in err.read_text()   # v1.3.0: same key, any case -> suggest Change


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


# --------------------------------------------------------------------------- v1.3.0: Change / Remove
def _apply(tmp_path, **fields):
    (tmp_path / "b.md").write_text(body(**fields), encoding="utf-8")
    out, err = tmp_path / "s.json", tmp_path / "e.md"
    rc = sr.main(["apply", "--body-file", str(tmp_path / "b.md"), "--issue", "5", "--out", str(out),
                  "--error-out", str(err)])
    return rc, (json.loads(out.read_text()) if rc == 0 else err.read_text())


def _rows(path):
    return [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]


def test_form_has_action_dropdown_with_add_default():
    text = FORM.read_text(encoding="utf-8")
    assert "label: Action" in text and "- Add" in text and "- Change" in text and "- Remove" in text


def test_missing_action_means_add_for_old_issues():
    f = sr.parse_issue_form(body(rule_type="Word swap (swaps.tsv)", old="x", new="y", reason="r"))
    f.pop("op", None)
    assert sr.build_row(f)["op"] == "add"


def test_add_existing_key_points_to_change(repo_copy, tmp_path):
    old, new = next(iter(jk.REPLACEMENTS.items()))
    rc, err = _apply(tmp_path, rule_type="Word swap (swaps.tsv)", op="Add", old=old, new=new + "z", reason="r")
    assert rc == 2 and "Action: Change" in err


def test_change_swap_in_place_keeps_order_and_comments(repo_copy, tmp_path):
    path = repo_copy / "swaps.tsv"
    before = path.read_text(encoding="utf-8").splitlines()
    old, new = list(jk.REPLACEMENTS.items())[10]
    rc, s = _apply(tmp_path, rule_type="Word swap (swaps.tsv)", op="Change", old=old.upper(), new=new + "ed", reason="r")
    assert rc == 0, s
    after = path.read_text(encoding="utf-8").splitlines()
    assert len(after) == len(before)
    changed = [(a, b) for a, b in zip(before, after) if a != b]
    assert changed == [(f"{old}\t{new}", f"{old}\t{new}ed")]
    assert s["old_row"] == f"{old}\t{new}" and s["new_row"] == f"{old}\t{new}ed"
    assert s["title"].startswith(f"Rule: change swap '{old.upper()}'")


def test_change_identical_rejected(repo_copy, tmp_path):
    old, new = next(iter(jk.REPLACEMENTS.items()))
    rc, err = _apply(tmp_path, rule_type="Word swap (swaps.tsv)", op="Change", old=old, new=new, reason="r")
    assert rc == 2 and "identical" in err


def test_remove_swap(repo_copy, tmp_path):
    path = repo_copy / "swaps.tsv"
    n = len(_rows(path))
    old, new = list(jk.REPLACEMENTS.items())[-1]
    rc, s = _apply(tmp_path, rule_type="Word swap (swaps.tsv)", op="Remove", old=old, reason="r")
    assert rc == 0, s
    assert len(_rows(path)) == n - 1 and f"{old}\t{new}" not in _rows(path)
    assert s["old_row"] == f"{old}\t{new}" and s["new_row"] is None


def test_remove_missing_rule_rejected_and_file_untouched(repo_copy, tmp_path):
    before = (repo_copy / "swaps.tsv").read_bytes()
    rc, err = _apply(tmp_path, rule_type="Word swap (swaps.tsv)", op="Remove", old="zzqx", reason="r")
    assert rc == 2 and "has no swap" in err
    assert (repo_copy / "swaps.tsv").read_bytes() == before


def test_change_type_marker_theme_only(repo_copy, tmp_path):
    e = jk.TYPES[0]
    rc, s = _apply(tmp_path, rule_type="Jesus-type marker (jesus_types.tsv)", op="Change", ref=e["ref"],
                   target=e["target"], occurrence=str(e["occurrence"]), theme="New theme text", reason="r")
    assert rc == 0, s
    assert s["new_row"] == f"{e['ref']}\t{e['target']}\t{e['occurrence']}\t{e['match']}\tNew theme text"


def test_change_type_marker_new_target_checked_in_verse(repo_copy, tmp_path):
    e = next(t for t in jk.TYPES if t["ref"] == "Ge 3:15")
    rc, err = _apply(tmp_path, rule_type="Jesus-type marker (jesus_types.tsv)", op="Change", ref="Ge 3:15",
                     target=e["target"], occurrence="1", new_target="giraffe", reason="r")
    assert rc == 2 and "not in the processed text" in err


def test_remove_only_marker_of_a_book_rejected(repo_copy, tmp_path):
    by_book = {}
    for t in jk.TYPES:
        by_book.setdefault(t["abbr"], []).append(t)
    e = next(v[0] for v in by_book.values() if len(v) == 1)
    rc, err = _apply(tmp_path, rule_type="Jesus-type marker (jesus_types.tsv)", op="Remove", ref=e["ref"],
                     target=e["target"], occurrence=str(e["occurrence"]), reason="r")
    assert rc == 2 and "only Jesus-type marker" in err


def test_change_and_remove_pronoun_override(repo_copy, tmp_path):
    path = repo_copy / "divine_pronouns.tsv"
    o = jk.PRONOUN_OVERRIDES[0]   # whichever override exists, so the test survives bot edits
    ref = o["ref"]
    rc, s = _apply(tmp_path, rule_type="Divine pronoun override (divine_pronouns.tsv)", op="Change", ref=ref,
                   pronoun=o["word"], occurrence=str(o["occurrence"]), note="Changed note", reason="r")
    assert rc == 0, s
    assert s["new_row"] == f"{ref}\t{o['word']}\t{o['occurrence']}\t{o['action']}\tChanged note"
    n = len(_rows(path))
    rc, s = _apply(tmp_path, rule_type="Divine pronoun override (divine_pronouns.tsv)", op="Remove", ref=ref,
                   pronoun=o["word"], occurrence=str(o["occurrence"]), reason="r")
    assert rc == 0, s
    assert len(_rows(path)) == n - 1
    assert not any(r.startswith(f"{ref}\t{o['word']}\t{o['occurrence']}\t") for r in _rows(path))


def test_pr_body_shows_old_and_new_rows(tmp_path):
    old, new = tmp_path / "o.txt", tmp_path / "n.txt"
    old.write_text("JOHN\n1:1: a\n")
    new.write_text("JOHN\n1:1: a\n")
    summary = {"op": "change", "file": "swaps.tsv", "issue": 4, "author": "u", "old_row": "x\ty",
               "new_row": "x\tz", "notes": [], "fields": {"old": "x", "new": "z", "resolved": ["x", "z"]}, "title": "t"}
    (tmp_path / "s.json").write_text(json.dumps(summary))
    sr.main(["diff", "--old", str(old), "--new", str(new), "--summary", str(tmp_path / "s.json"),
             "--out", str(tmp_path / "pr.md")])
    md = (tmp_path / "pr.md").read_text()
    assert md.startswith("Changes one row in `swaps.tsv`")
    assert "- x\ty" in md and "+ x\tz" in md and "resolved" not in md


def test_failing_tests_listed_in_pr_body(tmp_path):
    log = "....F\nFAILED tests/test_jesus_types.py::test_genesis_3_15_example - AssertionError: x\n1 failed, 4 passed\n"
    assert sr.failed_tests(log) == ["tests/test_jesus_types.py::test_genesis_3_15_example"]
    md = sr.pr_body({"op": "remove", "file": "swaps.tsv", "issue": 1, "author": "u", "old_row": "a\tb",
                     "new_row": None, "notes": [], "fields": {"old": "a"}}, [], 0,
                    sr.failed_tests(log))
    assert "1 test(s) fail" in md and "test_genesis_3_15_example" in md


def test_pronoun_divine_action_add_and_change(repo_copy, tmp_path):
    # NEW v1.4.0: `divine` = HE / HIM without [JESUS]; the form offers it and the tool accepts it.
    assert "- divine" in FORM.read_text(encoding="utf-8")
    path = repo_copy / "divine_pronouns.tsv"
    rc, s = _apply(tmp_path, rule_type="Divine pronoun override (divine_pronouns.tsv)", op="Add", ref="Ge 1:5",
                   pronoun="he", occurrence="1", action="divine", note="GOD", reason="r")
    assert rc == 0, s
    assert "Ge 1:5\the\t1\tdivine\tGOD" in _rows(path)
    rc, s = _apply(tmp_path, rule_type="Divine pronoun override (divine_pronouns.tsv)", op="Change", ref="Ge 1:5",
                   pronoun="he", occurrence="1", action="include", reason="r")
    assert rc == 0, s
    assert s["new_row"] == "Ge 1:5\the\t1\tinclude\tGOD"

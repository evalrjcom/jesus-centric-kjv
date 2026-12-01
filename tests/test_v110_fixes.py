"""Regression tests for the v1.1.0 audit fixes."""
import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import divine_pronouns as dp  # noqa: E402
import jesus_centric_kjv_processor as jk  # noqa: E402


def test_version_constants_agree():
    assert jk.__version__ == dp.__version__
    assert f"Version: {jk.__version__}" in jk.__doc__
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert f'VIEWER_VERSION = "{jk.__version__}"' in html
    # CHANGED v1.2.0: every versioned file is bumped together
    for rel in (".github/workflows/process-kjv.yml", ".github/workflows/rule-suggestion-pr.yml",
                ".github/ISSUE_TEMPLATE/rule-suggestion.yml"):
        assert f"version {jk.__version__}" in (ROOT / rel).read_text(), rel
    for rel in ("tools/suggestion_to_rule.py", "tests_browser/test_viewer.py", "red_letter.py",
                "tools/build_red_letter.py", "tests/test_red_letter.py"):   # CHANGED v1.5.0
        assert f"Version: {jk.__version__}" in (ROOT / rel).read_text(), rel
    assert f"(v{jk.__version__})" in (ROOT / "README.md").read_text()


def test_single_pass_engine_matches_sequential_reference():
    # Reference: the old engine (one re.sub per swap, longest first). Sample every 50th verse.
    def sequential(line):
        for pattern, new in jk.COMPILED_REPLACEMENTS:
            line = pattern.sub(lambda m, new=new: jk.match_case(m.group(0), new), line)
        return jk.ART_VERB_PATTERN.sub(lambda m: jk.match_case(m.group(0), "are"), line)
    verses, _ = jk.load_pce()
    for v in verses[::50]:
        t = jk.render_text(v["text"])
        assert jk.modernize_line(t) == sequential(t), (v["abbr"], v["chapter"], v["verse"])


def test_swap_keys_differing_only_in_case_rejected(tmp_path):
    p = tmp_path / "s.tsv"
    p.write_text("unto\tto\nUnto\tTo\n", encoding="utf-8")
    with pytest.raises(jk.SwapsError, match="differs only in case"):
        jk.load_swaps(p)


def test_strict_titles_only_marks_capitalized_titles():
    assert jk.add_jesus_marker("bring a lamb of the first year", strict=True) == "bring a lamb of the first year"
    assert jk.add_jesus_marker("the Lamb that was slain", strict=True) == "the LAMB[JESUS] that was slain"
    assert jk.add_jesus_marker("Son of man, prophesy", strict=True) == "SON OF MAN[JESUS], prophesy"
    assert jk.add_jesus_marker("son of man, prophesy", strict=True) == "son of man, prophesy"
    # default (loose) behaviour is unchanged
    assert jk.add_jesus_marker("bring a lamb") == "bring a LAMB[JESUS]"


def test_sha256_check(tmp_path):
    good = hashlib.sha256(jk.DEFAULT_PCE_PATH.read_bytes()).hexdigest()
    jk.load_pce(jk.DEFAULT_PCE_PATH, sha256=good)
    with pytest.raises(jk.PCEError, match="sha256 mismatch"):
        jk.load_pce(jk.DEFAULT_PCE_PATH, sha256="0" * 64)


def test_undecodable_source_is_a_clean_error(tmp_path):
    p = tmp_path / "bad.txt"
    p.write_bytes(b"Ge 1:1 \x81\x8d\x8f\n")   # bytes undefined in cp1252, invalid UTF-8
    with pytest.raises(jk.PCEError, match="not UTF-8 or Windows-1252"):
        jk.load_pce(p)


def test_is_pce_file_survives_split_utf8(tmp_path):
    # 4096-byte sniff boundary falls inside U+201D (E2 80 9D): used to raise in strict cp1252
    body = "Ge 1:1 " + "a" * (4096 - 7 - 1) + "” rest\n"
    p = tmp_path / "x.txt"
    p.write_text(body, encoding="utf-8")
    assert jk._is_pce_file(p)
    with pytest.raises(jk.PCEError, match="file not found"):
        jk._is_pce_file(tmp_path / "missing.txt")


def test_legacy_headers_pass_through_verbatim(tmp_path):
    src = tmp_path / "in.txt"
    src.write_text("THE SONG OF SOLOMON\n1:1: The song of songs, which is Solomon's.\n", encoding="utf-8")
    out = tmp_path / "out.txt"
    jk.main([str(src), str(out)])
    assert out.read_text(encoding="utf-8").splitlines()[0] == "THE SONG OF SOLOMON"


def test_cli_rejects_same_input_and_output(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("JOHN\n1:1: x\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        jk.main([str(f), str(f)])


def test_atomic_write_leaves_no_temp_files(tmp_path):
    target = tmp_path / "sub" / "o.txt"
    jk.atomic_write_text(target, "hello\n")
    assert target.read_text() == "hello\n"
    assert [x.name for x in target.parent.iterdir()] == ["o.txt"]


def test_review_csv_is_formula_safe(tmp_path):
    d = {"ref": "Ge 1:1", "word": "he", "occurrence": 1, "start": 0, "end": 2, "kind": "ambiguous",
         "referent": None, "confidence": "low", "reason": "=HYPERLINK(1)", "status": "skip",
         "already": False, "before": "a,b", "after": "c\rd"}
    _, csv_path = dp.write_review([d], tmp_path / "out" / "rev", [b[0] for b in jk.BOOKS])
    txt = csv_path.read_bytes().decode("utf-8")
    assert "'=HYPERLINK(1)" in txt and '"a,b"' in txt and '"c\rd"' in txt

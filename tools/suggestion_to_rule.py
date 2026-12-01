#!/usr/bin/env python3
"""Turn a "Rule suggestion" issue (.github/ISSUE_TEMPLATE/rule-suggestion.yml) into a TSV row.

Version: 1.2.0

Used by .github/workflows/rule-suggestion-pr.yml, also runnable locally:

  # 1. parse + validate the issue body, append the row to the right TSV (repo files are edited)
  python3 tools/suggestion_to_rule.py apply --body-file body.md --issue 42 --out summary.json

  # 2. after re-running the processor, describe the effect (markdown for the PR body)
  python3 tools/suggestion_to_rule.py diff --old old.txt --new docs/jesus_centric_kjv_all66.txt \
      --summary summary.json --out pr_body.md

Security notes:
  * The issue body is untrusted. It is only ever read from a file or env var, never put on a shell
    command line. Fields are length-capped, and tabs, newlines, control characters and a leading
    '#' are rejected, so one form can only ever add one well-formed row.
  * Text echoed into markdown (PR body, issue comments) is escaped, and code fences cannot be broken.
Exit codes: 0 ok, 2 validation error (message in --error-out, for the issue comment), 1 internal error.
"""
import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

__version__ = "1.2.0"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import divine_pronouns as dp  # noqa: E402
import jesus_centric_kjv_processor as jk  # noqa: E402

# Issue-form labels (must match rule-suggestion.yml) -> keys used here.
FIELDS = {
    "rule type": "rule_type",
    "verse reference": "ref",
    "word swap: old kjv word or phrase": "old",
    "word swap: modern replacement": "new",
    "jesus-type marker: target word or phrase": "target",
    "occurrence in the verse": "occurrence",
    "jesus-type marker: match strength": "match",
    "jesus-type marker: theme": "theme",
    "divine pronoun: word": "pronoun",
    "divine pronoun: action": "action",
    "divine pronoun: note": "note",
    "current text (optional)": "current_text",
    "reason": "reason",
}
KIND_BY_CHOICE = {
    "word swap (swaps.tsv)": "swap",
    "jesus-type marker (jesus_types.tsv)": "type",
    "divine pronoun override (divine_pronouns.tsv)": "pronoun",
}
FILE_BY_KIND = {"swap": jk.DEFAULT_SWAPS_PATH, "type": jk.DEFAULT_TYPES_PATH, "pronoun": jk.DEFAULT_PRONOUNS_PATH}
MAX_SHORT, MAX_LONG = 80, 300
NO_RESPONSE = "_no response_"


class SuggestionError(ValueError):
    """A problem the issue author can fix; the message is posted back on the issue."""


# --------------------------------------------------------------------------- parsing
def parse_issue_form(body: str) -> dict:
    """GitHub renders an issue form as '### <label>' headings, each followed by its value."""
    out, key, buf = {}, None, []

    def flush():
        if key is not None:
            val = "\n".join(buf).strip()
            out[key] = "" if val.lower() == NO_RESPONSE else val

    for line in (body or "").replace("\r\n", "\n").split("\n"):
        m = re.match(r"^###\s+(.+?)\s*$", line)
        if m:
            flush()
            key, buf = FIELDS.get(m.group(1).strip().lower()), []
            continue
        if key is not None:
            buf.append(line)
    flush()
    return out


def clean_field(value: str, name: str, required=True, max_len=MAX_SHORT) -> str:
    v = unicodedata.normalize("NFC", (value or "").strip())
    if not v:
        if required:
            raise SuggestionError(f"**{name}** is required for this rule type.")
        return ""
    if len(v) > max_len:
        raise SuggestionError(f"**{name}** is too long ({len(v)} characters, max {max_len}).")
    if any(unicodedata.category(c) == "Cc" for c in v):   # tabs, newlines and other control chars
        raise SuggestionError(f"**{name}** must be a single line without tabs.")
    if v.startswith("#"):
        raise SuggestionError(f"**{name}** must not start with '#' (that would turn the row into a comment).")
    return v


def _book_key(s: str) -> str:
    s = s.lower().replace(".", " ")
    s = re.sub(r"^(first|1st)\s+", "1 ", s)
    s = re.sub(r"^(second|2nd)\s+", "2 ", s)
    s = re.sub(r"^(third|3rd)\s+", "3 ", s)
    s = re.sub(r"^(iii|ii|i)\s+", lambda m: {"i": "1 ", "ii": "2 ", "iii": "3 "}[m.group(1)], s)
    s = re.sub(r"^the\s+", "", s)
    return re.sub(r"\s+", "", s)


BOOK_LOOKUP = {}
for _abbr, _name, _header in jk.BOOKS:
    for _alias in (_abbr, _name, _header):
        BOOK_LOOKUP[_book_key(_alias)] = _abbr
BOOK_LOOKUP.update({"psalm": "Ps", "songofsongs": "Song", "revelations": "Re", "canticles": "Song"})


def parse_ref(text: str) -> str:
    """'John 3:16', 'Joh 3:16', '1 Samuel 3:4', 'First Samuel 3:4', 'Psalm 23:2' -> PCE 'Joh 3:16'."""
    t = clean_field(text, "Verse reference")
    m = re.match(r"^(.+?)\s*(\d+)\s*:\s*(\d+)$", t)
    if not m:
        raise SuggestionError(f"**Verse reference** {t!r} must look like `John 3:16` (one verse, no range).")
    abbr = BOOK_LOOKUP.get(_book_key(m.group(1)))
    if not abbr:
        raise SuggestionError(f"**Verse reference**: unknown book {m.group(1)!r}.")
    return f"{abbr} {int(m.group(2))}:{int(m.group(3))}"


def parse_occurrence(text: str) -> int:
    t = (text or "").strip() or "1"
    if not re.fullmatch(r"\d{1,2}", t) or int(t) < 1:
        raise SuggestionError("**Occurrence in the verse** must be a whole number from 1 to 99.")
    return int(t)


# --------------------------------------------------------------------------- building the row
def build_row(form: dict) -> dict:
    """Validate the form fields and return {kind, file, row, fields}; raises SuggestionError."""
    choice = (form.get("rule_type") or "").strip().lower()
    kind = KIND_BY_CHOICE.get(choice)
    if not kind:
        raise SuggestionError("Pick a **Rule type**.")
    # Reason is free text (may span lines); it is never written into a TSV, only required.
    if not (form.get("reason") or "").strip():
        raise SuggestionError("Please fill in **Reason** so a maintainer can review the change.")
    if kind == "swap":
        old = clean_field(form.get("old"), "Word swap: old KJV word or phrase")
        new = clean_field(form.get("new"), "Word swap: modern replacement")
        if old.lower() == new.lower():
            raise SuggestionError("The replacement is the same as the old word.")
        if not re.search(r"\w", old):
            raise SuggestionError("The old word must contain letters.")
        fields = {"old": old, "new": new}
        row = f"{old}\t{new}"
    elif kind == "type":
        ref = parse_ref(form.get("ref"))
        target = clean_field(form.get("target"), "Jesus-type marker: target word or phrase")
        occ = parse_occurrence(form.get("occurrence"))
        match = (form.get("match") or "").strip().lower()
        if match not in jk.TYPE_MATCH_LEVELS:
            raise SuggestionError(f"**Match strength** must be one of {', '.join(jk.TYPE_MATCH_LEVELS)}.")
        theme = clean_field(form.get("theme"), "Jesus-type marker: theme", max_len=MAX_LONG)
        fields = {"ref": ref, "target": target, "occurrence": occ, "match": match, "theme": theme}
        row = f"{ref}\t{target}\t{occ}\t{match}\t{theme}"
    else:
        ref = parse_ref(form.get("ref"))
        word = (form.get("pronoun") or "").strip().lower()
        if word not in ("he", "him"):
            raise SuggestionError("**Divine pronoun: word** must be `he` or `him`.")
        occ = parse_occurrence(form.get("occurrence"))
        action = (form.get("action") or "").strip().lower()
        if action not in dp.ACTIONS:
            raise SuggestionError("**Divine pronoun: action** must be `include` or `exclude`.")
        note = clean_field(form.get("note"), "Divine pronoun: note", required=False, max_len=MAX_LONG)
        fields = {"ref": ref, "word": word, "occurrence": occ, "action": action, "note": note}
        row = f"{ref}\t{word}\t{occ}\t{action}" + (f"\t{note}" if note else "")
    return {"kind": kind, "file": FILE_BY_KIND[kind].name, "row": row, "fields": fields}


def _verse_map():
    verses, _ = jk.load_pce()
    return {f"{v['abbr']} {v['chapter']}:{v['verse']}": v for v in verses}, verses


def check_against_text(rule: dict, path: Path) -> list:
    """Fast checks that need the Bible text. Returns notes; raises SuggestionError on a dead rule.
    The full processor run in CI is the final check (it also catches unused pronoun overrides)."""
    notes = []
    by_ref, verses = _verse_map()
    f = rule["fields"]
    if rule["kind"] == "swap":
        rx = jk.make_pattern(f["old"])
        hits = sum(1 for v in verses if rx.search(jk.render_text(v["text"])))
        if not hits:
            raise SuggestionError(f"`{md_code(f['old'])}` does not occur in the KJV text, so the swap would do nothing.")
        shadow = [k for k in jk.REPLACEMENTS if len(k) > len(f["old"]) and jk.make_pattern(f["old"]).search(k)]
        if shadow:
            notes.append("Longer existing swaps win where they overlap: " + ", ".join(f"`{md_code(k)}`" for k in shadow[:5]))
        notes.append(f"Occurs in {hits} verse(s) of the PCE source.")
    else:
        if f["ref"] not in by_ref:
            raise SuggestionError(f"{f['ref']} is not a verse in the KJV (check the chapter and verse numbers).")
        if rule["kind"] == "type":
            v = by_ref[f["ref"]]
            line = jk.process_line(f"{v['chapter']}:{v['verse']}: {jk.render_text(v['text'])}")
            entry = {"ref": f["ref"], "target": f["target"], "occurrence": f["occurrence"]}
            try:
                _, status = jk.apply_type_marker(line.partition(": ")[2], entry)
            except jk.TypesError:
                raise SuggestionError(f"Target `{md_code(f['target'])}` (occurrence {f['occurrence']}) is not in "
                                      f"the processed text of {f['ref']}:\n\n> {md_quote(line)}") from None
            if status == "already":
                notes.append("That word already carries [JESUS]; the row documents the type but changes no text.")
        else:
            text = jk.render_text(by_ref[f["ref"]]["text"])
            n = len(re.findall(rf"\b{f['word']}\b", text, re.I))
            if n < f["occurrence"]:
                raise SuggestionError(f"{f['ref']} has {n} `{f['word']}`, so occurrence {f['occurrence']} does not exist.")
    return notes


def append_row(path: Path, row: str) -> None:
    raw = path.read_bytes().decode("utf-8-sig")
    sep = "" if raw.endswith("\n") or not raw else "\n"
    path.write_text(raw + sep + row + "\n", encoding="utf-8", newline="\n")


def validate_file(kind: str, path: Path) -> None:
    """Re-load the edited TSV with the processor's own loader (duplicates, case clashes, format)."""
    try:
        if kind == "swap":
            jk.load_swaps(path)
        elif kind == "type":
            jk.load_types(path)
        else:
            dp.load_overrides(path, jk.BOOK_INDEX)
    except (jk.SwapsError, jk.TypesError, dp.OverridesError) as e:
        msg = str(e).replace(str(ROOT) + "/", "")
        raise SuggestionError(f"The row conflicts with `{path.name}`: {md_code(msg)}") from None


# --------------------------------------------------------------------------- markdown helpers
def md_code(s) -> str:
    return str(s).replace("`", "'")


def md_quote(s) -> str:
    return str(s).replace("\n", " ")[:600]


def md_cell(s) -> str:
    return md_code(s).replace("|", "\\|").replace("\n", " ")


# --------------------------------------------------------------------------- output diff
def read_output(path: Path) -> dict:
    """Processed text -> {(header, 'C:V'): text}."""
    out, header = {}, None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(\d+:\d+): (.*)$", line)
        if m and header:
            out[(header, m.group(1))] = m.group(2)
        elif line.strip():
            header = line.strip()
    return out


def diff_outputs(old: Path, new: Path, limit=25) -> list:
    a, b = read_output(old), read_output(new)
    return [(k, a.get(k, ""), b.get(k, "")) for k in b if a.get(k) != b.get(k)][:limit], \
        sum(1 for k in b if a.get(k) != b.get(k))


def pr_title(rule: dict, issue: int) -> str:
    f = rule["fields"]
    if rule["kind"] == "swap":
        what = f"swap '{f['old']}' -> '{f['new']}'"
    elif rule["kind"] == "type":
        what = f"[JESUS] after '{f['target']}' in {f['ref']}"
    else:
        what = f"{f['action']} {f['word']} #{f['occurrence']} in {f['ref']}"
    return f"Rule: {what} (#{issue})"[:120]


def pr_body(summary: dict, changes: list, total: int) -> str:
    f = summary["fields"]
    lines = [f"Adds one row to `{summary['file']}` from #{summary['issue']} (opened by @{summary['author']}).", "",
             "| Field | Value |", "|---|---|"]
    lines += [f"| {k} | {md_cell(v)} |" for k, v in f.items()]
    lines += ["", "```tsv", summary["row"].replace("```", "'''"), "```", ""]
    for n in summary.get("notes", []):
        lines.append(f"- {n}")
    lines += ["", f"### Effect on the processed text: {total} verse(s) changed", ""]
    if not changes:
        lines.append("_No verse text changes (the row is documentation only, or matches what the heuristic already did)._")
    for (header, ref), before, after in changes:
        lines += [f"**{header.title()} {ref}**", "", "```diff", f"- {before}".replace("```", "'''"),
                  f"+ {after}".replace("```", "'''"), "```", ""]
    if total > len(changes):
        lines.append(f"_…and {total - len(changes)} more._")
    lines += ["", f"Closes #{summary['issue']}", "", "<!-- rule-suggestion-bot -->"]
    return "\n".join(lines)


# --------------------------------------------------------------------------- CLI
def cmd_apply(args) -> int:
    body = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else sys.stdin.read()
    try:
        rule = build_row(parse_issue_form(body))
        path = ROOT / rule["file"]
        notes = check_against_text(rule, path)
        original = path.read_bytes()
        append_row(path, rule["row"])
        try:
            validate_file(rule["kind"], path)
        except SuggestionError:
            path.write_bytes(original)   # undo: leave the repo file exactly as it was
            raise
    except SuggestionError as e:
        if args.error_out:
            Path(args.error_out).write_text(str(e) + "\n", encoding="utf-8")
        print(f"suggestion rejected: {e}", file=sys.stderr)
        return 2
    rule.update({"notes": notes, "issue": args.issue, "author": args.author or "unknown",
                 "title": pr_title(rule, args.issue)})
    if args.out:
        Path(args.out).write_text(json.dumps(rule, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rule, ensure_ascii=False))
    return 0


def cmd_diff(args) -> int:
    summary = json.loads(Path(args.summary).read_text(encoding="utf-8"))
    changes, total = diff_outputs(Path(args.old), Path(args.new))
    Path(args.out).write_text(pr_body(summary, changes, total), encoding="utf-8")
    print(f"{total} verse(s) changed")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("apply", help="parse the issue body and append the row")
    a.add_argument("--body-file", help="issue body (markdown); default: stdin")
    a.add_argument("--issue", type=int, required=True)
    a.add_argument("--author", default="")
    a.add_argument("--out", help="write the summary JSON here")
    a.add_argument("--error-out", help="write a user-facing error message here on rejection")
    d = sub.add_parser("diff", help="write the PR body from old/new processed text")
    d.add_argument("--old", required=True)
    d.add_argument("--new", required=True)
    d.add_argument("--summary", required=True)
    d.add_argument("--out", required=True)
    args = p.parse_args(argv)
    return cmd_apply(args) if args.cmd == "apply" else cmd_diff(args)


if __name__ == "__main__":
    sys.exit(main())

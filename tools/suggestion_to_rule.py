#!/usr/bin/env python3
"""Turn a "Rule suggestion" issue (.github/ISSUE_TEMPLATE/rule-suggestion.yml) into a TSV edit.

Version: 2.10.0

Each suggestion makes exactly one edit to swaps.tsv, jesus_types.tsv or divine_pronouns.tsv:
  Add     append a new row (rejected if a row with the same key exists)
  Change  rewrite the row with that key in place (rejected if none exists, or nothing changes)
  Remove  delete the row with that key (rejected if none exists)
Row keys: swap = old word (case-insensitive); Jesus-type marker = verse + target + occurrence;
divine pronoun = verse + he/him/his/himself + occurrence. Comments, blank lines and row order are preserved.

Used by .github/workflows/rule-suggestion-pr.yml, also runnable locally:

  # 1. parse + validate the issue body and edit the right TSV (repo files are changed)
  python3 tools/suggestion_to_rule.py apply --body-file body.md --issue 42 --out summary.json

  # 2. after re-running the processor, describe the effect (markdown for the PR body)
  python3 tools/suggestion_to_rule.py diff --old old.txt --new docs/jesus_centric_kjv_all66.txt \
      --summary summary.json --out pr_body.md

Security notes:
  * The issue body is untrusted. It is only ever read from a file or env var, never put on a shell
    command line. Fields are length-capped, and tabs, newlines, control characters and a leading
    '#' are rejected, so one form can only ever touch one well-formed row.
  * Text echoed into markdown (PR body, issue comments) is escaped, and code fences cannot be broken.
  * On any rejection the TSV is restored byte for byte.
Exit codes: 0 ok, 2 validation error (message in --error-out, for the issue comment), 1 internal error.
"""
import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

__version__ = "2.10.0"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import divine_pronouns as dp  # noqa: E402
import jesus_centric_kjv_processor as jk  # noqa: E402

# Issue-form labels (must match rule-suggestion.yml) -> keys used here.
FIELDS = {
    "rule type": "rule_type",
    "action": "op",                                        # NEW v1.3.0: Add / Change / Remove
    "verse reference": "ref",
    "word swap: old kjv word or phrase": "old",
    "word swap: modern replacement": "new",
    "jesus-type marker: target word or phrase": "target",
    "jesus-type marker: new target (change only)": "new_target",   # NEW v1.3.0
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
OPS = {"add": "add", "change": "change", "remove": "remove",
       "add a new rule": "add", "change an existing rule": "change", "remove an existing rule": "remove"}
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
            raise SuggestionError(f"**{name}** is required for this rule type and action.")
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


def _choice(value, allowed, name, required):
    v = (value or "").strip().lower()
    if not v:
        if required:
            raise SuggestionError(f"Pick **{name}**.")
        return ""
    if v not in allowed:
        raise SuggestionError(f"**{name}** must be one of {', '.join(allowed)}.")
    return v


# --------------------------------------------------------------------------- building the request
def build_row(form: dict) -> dict:
    """Validate the form. Returns {op, kind, file, key, fields, row}; `row` is set for Add only
    (Change / Remove rows are resolved against the file in apply_to_file). Raises SuggestionError."""
    kind = KIND_BY_CHOICE.get((form.get("rule_type") or "").strip().lower())
    if not kind:
        raise SuggestionError("Pick a **Rule type**.")
    # Backward compatible: issues opened with the v1.2.0 form have no Action field -> Add.
    op = OPS.get((form.get("op") or "add").strip().lower())
    if not op:
        raise SuggestionError("**Action** must be Add, Change or Remove.")
    # Reason is free text (may span lines); it is never written into a TSV, only required.
    if not (form.get("reason") or "").strip():
        raise SuggestionError("Please fill in **Reason** so a maintainer can review the change.")
    add, change = op == "add", op == "change"
    row = None
    if kind == "swap":
        old = clean_field(form.get("old"), "Word swap: old KJV word or phrase")
        new = clean_field(form.get("new"), "Word swap: modern replacement", required=add or change)
        if new and old.lower() == new.lower():
            raise SuggestionError("The replacement is the same as the old word.")
        if not re.search(r"\w", old):
            raise SuggestionError("The old word must contain letters.")
        key = (old.lower(),)
        fields = {"old": old, "new": new} if new else {"old": old}
        if add:
            row = f"{old}\t{new}"
    elif kind == "type":
        ref = parse_ref(form.get("ref"))
        target = clean_field(form.get("target"), "Jesus-type marker: target word or phrase")
        occ = parse_occurrence(form.get("occurrence"))
        match = _choice(form.get("match"), jk.TYPE_MATCH_LEVELS, "Jesus-type marker: match strength", add)
        theme = clean_field(form.get("theme"), "Jesus-type marker: theme", required=add, max_len=MAX_LONG)
        new_target = clean_field(form.get("new_target"), "Jesus-type marker: new target (change only)",
                                 required=False) if change else ""
        key = (ref, target.lower(), occ)
        fields = {"ref": ref, "target": target, "occurrence": occ}
        fields.update({k: v for k, v in (("new_target", new_target), ("match", match), ("theme", theme)) if v})
        if add:
            row = f"{ref}\t{target}\t{occ}\t{match}\t{theme}"
    else:
        ref = parse_ref(form.get("ref"))
        word = _choice(form.get("pronoun"), ("he", "him", "his", "himself"), "Divine pronoun: word", True)
        occ = parse_occurrence(form.get("occurrence"))
        action = _choice(form.get("action"), dp.ACTIONS, "Divine pronoun: action", add)
        note = clean_field(form.get("note"), "Divine pronoun: note", required=False, max_len=MAX_LONG)
        key = (ref, word, occ)
        fields = {"ref": ref, "word": word, "occurrence": occ}
        fields.update({k: v for k, v in (("action", action), ("note", note)) if v})
        if add:
            row = f"{ref}\t{word}\t{occ}\t{action}" + (f"\t{note}" if note else "")
    return {"op": op, "kind": kind, "file": FILE_BY_KIND[kind].name, "key": list(key), "fields": fields,
            "row": row}


# --------------------------------------------------------------------------- editing the TSV
def _row_key(kind: str, line: str):
    """Key of a data row, or None for comments / blank / unparsable lines (left untouched)."""
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    f = [p.strip() for p in line.split("\t")]
    try:
        if kind == "swap":
            return (f[0].lower(),)
        if kind == "type":
            return (f[0], f[1].lower(), int(f[2]) if f[2] else 1)
        return (f[0], f[1].lower(), int(f[2]))
    except (IndexError, ValueError):
        return None


def _merge_change(kind: str, old_fields: list, fields: dict) -> list:
    """New field list for a Change: provided values replace, missing ones are kept."""
    f = list(old_fields)
    if kind == "swap":
        f[1] = fields["new"]
    elif kind == "type":
        f[1] = fields.get("new_target") or f[1]
        f[3] = fields.get("match") or f[3]
        f[4] = fields.get("theme") or f[4]
    else:
        f[3] = fields.get("action") or f[3]
        note = fields.get("note")
        if note:
            f = f[:4] + [note]
    return f


def apply_to_file(rule: dict, path: Path):
    """Make the edit in `path`. Returns (old_row, new_row); either may be None. Raises SuggestionError."""
    raw = path.read_bytes().decode("utf-8-sig")
    lines = raw.split("\n")
    trailing = raw.endswith("\n")
    if trailing:
        lines = lines[:-1]
    key = tuple(rule["key"])
    hits = [i for i, l in enumerate(lines) if _row_key(rule["kind"], l) == key]
    op = rule["op"]
    f = rule["fields"]
    if rule["kind"] == "swap":   # only build the description that applies (fields differ per kind)
        what = f"swap `{md_code(f['old'])}`"
    elif rule["kind"] == "type":
        what = f"marker for `{md_code(f['target'])}` #{f['occurrence']} in {f['ref']}"
    else:
        what = f"override for `{f['word']}` #{f['occurrence']} in {f['ref']}"
    if op == "add":
        if hits:
            raise SuggestionError(f"{rule['file']} already has a {what}: `{md_code(lines[hits[0]].strip())}`. "
                                  "Use **Action: Change** to edit it.")
        lines.append(rule["row"])
        old_row, new_row = None, rule["row"]
    else:
        if not hits:
            raise SuggestionError(f"{rule['file']} has no {what} to {op}. Check the spelling, verse and occurrence "
                                  "(they must match the existing row).")
        i = hits[0]
        old_fields = [p.strip() for p in lines[i].split("\t")]
        old_row = "\t".join(old_fields)
        if op == "remove":
            if rule["kind"] == "type":
                abbr = rule["key"][0].split()[0]
                others = [l for j, l in enumerate(lines) if j != i and (_row_key("type", l) or ("",))[0].split(" ")[0] == abbr]
                if not others:
                    raise SuggestionError(f"That is the only Jesus-type marker for {abbr}; every book keeps at "
                                          "least one. Use **Change** instead, or add a replacement first.")
            del lines[i]
            new_row = None
        else:
            new_fields = _merge_change(rule["kind"], old_fields, rule["fields"])
            new_row = "\t".join(new_fields)
            if new_row == old_row:
                raise SuggestionError("The change is identical to the existing row, so there is nothing to do.")
            lines[i] = new_row
            rule["fields"]["resolved"] = new_fields   # final values, used by the text checks
    path.write_text("\n".join(lines) + ("\n" if trailing or op == "add" else ""), encoding="utf-8", newline="\n")
    return old_row, new_row


def _verse_map():
    verses, _ = jk.load_pce()
    return {f"{v['abbr']} {v['chapter']}:{v['verse']}": v for v in verses}, verses


def check_against_text(rule: dict, path: Path) -> list:
    """Checks that need the Bible text. Returns notes; raises SuggestionError on a dead rule.
    Remove needs none (the processor run shows its effect). The full processor run in CI is the
    final check (it also catches unused pronoun overrides)."""
    notes = []
    if rule.get("op", "add") == "remove":
        return notes
    by_ref, verses = _verse_map()
    f = rule["fields"]
    if rule["kind"] == "swap":
        if rule.get("op", "add") == "change":
            return notes   # same key, new replacement: the old word was already accepted
        rx = jk.make_pattern(f["old"])
        hits = sum(1 for v in verses if rx.search(jk.render_text(v["text"])))
        if not hits:
            raise SuggestionError(f"`{md_code(f['old'])}` does not occur in the KJV text, so the swap would do nothing.")
        shadow = [k for k in jk.REPLACEMENTS if len(k) > len(f["old"]) and rx.search(k)]
        if shadow:
            notes.append("Longer existing swaps win where they overlap: " + ", ".join(f"`{md_code(k)}`" for k in shadow[:5]))
        notes.append(f"Occurs in {hits} verse(s) of the PCE source.")
        return notes
    if f["ref"] not in by_ref:
        raise SuggestionError(f"{f['ref']} is not a verse in the KJV (check the chapter and verse numbers).")
    if rule["kind"] == "type":
        target = (f.get("resolved") or [None, f["target"]])[1]
        v = by_ref[f["ref"]]
        line = jk.process_line(f"{v['chapter']}:{v['verse']}: {jk.render_text(v['text'])}")
        entry = {"ref": f["ref"], "target": target, "occurrence": f["occurrence"]}
        try:
            _, status = jk.apply_type_marker(line.partition(": ")[2], entry)
        except jk.TypesError:
            raise SuggestionError(f"Target `{md_code(target)}` (occurrence {f['occurrence']}) is not in "
                                  f"the processed text of {f['ref']}:\n\n> {md_quote(line)}") from None
        if status == "already":
            notes.append("That word already carries [JESUS]; the row documents the type but changes no text.")
    else:
        text = jk.render_text(by_ref[f["ref"]]["text"])
        n = len(re.findall(rf"\b{f['word']}\b", text, re.I))
        if n < f["occurrence"]:
            raise SuggestionError(f"{f['ref']} has {n} `{f['word']}`, so occurrence {f['occurrence']} does not exist.")
    return notes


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
        raise SuggestionError(f"The edit conflicts with `{path.name}`: {md_code(msg)}") from None


# --------------------------------------------------------------------------- markdown helpers
def md_code(s) -> str:
    return str(s).replace("`", "'")


def md_quote(s) -> str:
    return str(s).replace("\n", " ")[:600]


def md_cell(s) -> str:
    return md_code(s).replace("|", "\\|").replace("\n", " ")


def _unfence(s) -> str:
    return str(s).replace("```", "'''")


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


def diff_outputs(old: Path, new: Path, limit=25):
    a, b = read_output(old), read_output(new)
    changed = [k for k in b if a.get(k) != b.get(k)]
    return [(k, a.get(k, ""), b.get(k, "")) for k in changed[:limit]], len(changed)


def pr_title(rule: dict, issue: int) -> str:
    f, op = rule["fields"], rule.get("op", "add")
    verb = {"add": "", "change": "change ", "remove": "remove "}[op]
    if rule["kind"] == "swap":
        what = f"{verb}swap '{f['old']}'" + (f" -> '{f['new']}'" if op != "remove" else "")
    elif rule["kind"] == "type":
        what = (f"[JESUS] after '{f['target']}' in {f['ref']}" if op == "add"
                else f"{verb}[JESUS] marker '{f['target']}' in {f['ref']}")
    else:
        what = (f"{f['action']} {f['word']} #{f['occurrence']} in {f['ref']}" if op == "add"
                else f"{verb}pronoun override {f['word']} #{f['occurrence']} in {f['ref']}")
    return f"Rule: {what} (#{issue})"[:120]


def failed_tests(log_text: str) -> list:
    """'FAILED tests/x.py::name - msg' lines from a pytest -q log (msg dropped)."""
    out = []
    for line in (log_text or "").splitlines():
        m = re.match(r"^(?:FAILED|ERROR) (\S+)", line)
        if m:
            out.append(m.group(1))
    return out


def pr_body(summary: dict, changes: list, total: int, failures=None) -> str:
    op = summary.get("op", "add")
    old_row, new_row = summary.get("old_row"), summary.get("new_row", summary.get("row"))
    verb = {"add": "Adds one row to", "change": "Changes one row in", "remove": "Removes one row from"}[op]
    f = {k: v for k, v in summary["fields"].items() if k != "resolved"}
    lines = [f"{verb} `{summary['file']}` from #{summary['issue']} (opened by @{summary['author']}).", "",
             "| Field | Value |", "|---|---|"]
    lines += [f"| {k} | {md_cell(v)} |" for k, v in f.items()]
    lines += ["", "```diff"]
    if old_row:
        lines.append(_unfence("- " + old_row))
    if new_row:
        lines.append(_unfence("+ " + new_row))
    lines += ["```", ""]
    for n in summary.get("notes", []):
        lines.append(f"- {n}")
    lines += ["", f"### Effect on the processed text: {total} verse(s) changed", ""]
    if not changes:
        lines.append("_No verse text changes (the row is documentation only, or matches what the heuristic already did)._")
    for (header, ref), before, after in changes:
        lines += [f"**{header.title()} {ref}**", "", "```diff", _unfence(f"- {before}"), _unfence(f"+ {after}"), "```", ""]
    if total > len(changes):
        lines.append(f"_…and {total - len(changes)} more._")
    if failures:
        # CHANGED v1.3.0: a failing test no longer blocks the PR; it is opened as a draft so a maintainer
        # can update tests that pin the old rule (e.g. test_genesis_3_15_example) in the same PR.
        lines += ["", f"### ⚠️ {len(failures)} test(s) fail with this change", "",
                  "Usually a test that pins the old rule. Update it in this PR, or close the PR if the rule is wrong.",
                  "", "```text"] + [_unfence(x) for x in failures[:30]] + ["```"]
    lines += ["", f"Closes #{summary['issue']}", "", "<!-- rule-suggestion-bot -->"]
    return "\n".join(lines)


# --------------------------------------------------------------------------- CLI
def cmd_apply(args) -> int:
    body = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else sys.stdin.read()
    path, original = None, None
    try:
        rule = build_row(parse_issue_form(body))
        path = ROOT / rule["file"]
        original = path.read_bytes()
        old_row, new_row = apply_to_file(rule, path)
        notes = check_against_text(rule, path)
        validate_file(rule["kind"], path)
    except SuggestionError as e:
        if path is not None and original is not None:
            path.write_bytes(original)   # leave the repo file exactly as it was
        if args.error_out:
            Path(args.error_out).write_text(str(e) + "\n", encoding="utf-8")
        print(f"suggestion rejected: {e}", file=sys.stderr)
        return 2
    rule.update({"old_row": old_row, "new_row": new_row, "notes": notes, "issue": args.issue,
                 "author": args.author or "unknown", "title": pr_title(rule, args.issue)})
    if args.out:
        Path(args.out).write_text(json.dumps(rule, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rule, ensure_ascii=False))
    return 0


def cmd_diff(args) -> int:
    summary = json.loads(Path(args.summary).read_text(encoding="utf-8"))
    changes, total = diff_outputs(Path(args.old), Path(args.new))
    failures = failed_tests(Path(args.tests_log).read_text(encoding="utf-8", errors="replace")) if args.tests_log else []
    Path(args.out).write_text(pr_body(summary, changes, total, failures), encoding="utf-8")
    print(f"{total} verse(s) changed, {len(failures)} test(s) failing")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("apply", help="parse the issue body and edit the TSV")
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
    d.add_argument("--tests-log", help="pytest -q output; failing tests are listed in the PR body")
    args = p.parse_args(argv)
    return cmd_apply(args) if args.cmd == "apply" else cmd_diff(args)


if __name__ == "__main__":
    sys.exit(main())

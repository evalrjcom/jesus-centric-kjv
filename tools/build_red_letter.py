#!/usr/bin/env python3
"""Build red_letter.tsv (words of JESUS) from the eBible.org KJV in OSIS format.

Version: 2.10.0

Source: eng-kjv.osis.xml (public domain), e.g. https://github.com/seven1m/open-bibles. Its
<q who="Jesus" sID=.../> ... <q eID=.../> milestones mark the words of JESUS (eBible.org's \\wj markup).
Each verse's marked words are aligned with the PCE verse (docs/TEXT-PCE.txt) and written as word spans.

  python3 tools/build_red_letter.py --osis /path/to/eng-kjv.osis.xml [--out red_letter.tsv]

Run it again only to rebuild from scratch: hand edits to red_letter.tsv would be overwritten.
The OSIS file is untrusted input: it is size-capped and read with a regex tokenizer (no XML entity
expansion, no DTD / external entity loading).
"""
import argparse
import hashlib
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import jesus_centric_kjv_processor as jk  # noqa: E402
import red_letter as rl  # noqa: E402

__version__ = "2.10.0"
MAX_OSIS_BYTES = 64 * 1024 * 1024

# OSIS book ids -> this project's abbreviations (only books with words of JESUS need to be right, but
# the full NT is listed so a newer OSIS file with more markup still maps).
OSIS_BOOKS = {
    "Matt": "Mt", "Mark": "Mr", "Luke": "Lu", "John": "Joh", "Acts": "Ac", "Rom": "Ro", "1Cor": "1Co",
    "2Cor": "2Co", "Gal": "Ga", "Eph": "Eph", "Phil": "Php", "Col": "Col", "1Thess": "1Th", "2Thess": "2Th",
    "1Tim": "1Ti", "2Tim": "2Ti", "Titus": "Tit", "Phlm": "Phm", "Heb": "Heb", "Jas": "Jas", "1Pet": "1Pe",
    "2Pet": "2Pe", "1John": "1Jo", "2John": "2Jo", "3John": "3Jo", "Jude": "Jude", "Rev": "Re",
}
TOKEN = re.compile(r"<[^>]*>|[^<]+")
VERSE_START = re.compile(r'<verse\b[^>]*\bosisID="([^"]+)"[^>]*\bsID=')
JESUS_START = re.compile(r'<q\b[^>]*\bwho="Jesus"[^>]*\bsID=')


def parse_osis(text):
    """-> {ref: [(word, is_jesus), ...]} for every verse that has words of JESUS.

    Text is collected per verse as (chars, flag) pieces and split into words only at the end, so a word
    cut by a tag ("forth</transChange>.") stays one word; a word's flag is that of its first letter."""
    pieces, cur, jesus, skip = {}, None, False, 0
    for m in TOKEN.finditer(text):
        tok = m.group(0)
        if tok.startswith("<"):
            if (vs := VERSE_START.match(tok)):
                book, ch, v = vs.group(1).split(".")[:3]
                cur = f"{OSIS_BOOKS[book]} {ch}:{v}" if book in OSIS_BOOKS else None
                if cur:
                    pieces.setdefault(cur, [])
            elif tok.startswith("<verse") and "eID=" in tok:
                cur = None
            elif JESUS_START.match(tok):
                jesus = True
                # "<transChange>Saying,</transChange><q who="Jesus"/>Behold" (Mr 10:33) has no space
                # before the quote: the start of speech is always a word boundary
                if cur is not None and not skip and pieces[cur] and not pieces[cur][-1][0][-1:].isspace():
                    pieces[cur].append((" ", False))
            elif tok.startswith("<q") and "eID=" in tok:
                jesus = False
            elif re.match(r"<(title|note)\b", tok) and not tok.endswith("/>"):
                skip += 1
            elif re.match(r"</(title|note)>", tok):
                skip = max(0, skip - 1)
            continue
        if cur is None or skip:
            continue
        pieces[cur].append((html.unescape(tok), jesus))
    verses = {}
    for ref, parts in pieces.items():
        text = "".join(t for t, _ in parts)
        flags = [f for t, f in parts for _ in t]
        words = [(m.group(0), flags[m.start()]) for m in re.finditer(r"\S+", text)]
        if any(j for _, j in words):
            verses[ref] = words
    return verses


def spans_for(osis_words, pce_raw):
    """Word spans (1-based, inclusive) of pce_raw that align with JESUS words in osis_words."""
    pce = pce_raw.split()
    tmap = rl._token_map([w for w, _ in osis_words], pce)
    flags = [si is not None and osis_words[si][1] for si in tmap]
    spans, start = [], None
    for i, f in enumerate(flags + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            spans.append((start + 1, i))
            start = None
    return spans


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--osis", required=True, type=Path, help="eng-kjv.osis.xml")
    p.add_argument("--out", type=Path, default=ROOT / "red_letter.tsv")
    args = p.parse_args(argv)
    if args.osis.stat().st_size > MAX_OSIS_BYTES:
        sys.exit(f"{args.osis}: larger than {MAX_OSIS_BYTES} bytes")
    data = args.osis.read_bytes()
    osis = parse_osis(data.decode("utf-8"))
    verses, _ = jk.load_pce()
    raw = {f"{v['abbr']} {v['chapter']}:{v['verse']}": jk.render_text(v["text"], "strip") for v in verses}
    missing = sorted(set(osis) - set(raw))
    if missing:
        sys.exit(f"OSIS verses not in the PCE text: {', '.join(missing[:10])}")
    order = {ref: i for i, ref in enumerate(raw)}
    lines = [
        "# Words of JESUS (red letter): word spans in the PCE verse text (docs/TEXT-PCE.txt).",
        "# Columns: ref <TAB> start <TAB> end   (1-based word numbers, inclusive; words are split on spaces,",
        "# with PCE italic brackets dropped). Several rows per verse are allowed; they must not overlap.",
        "# Generated by tools/build_red_letter.py from the public-domain eBible.org KJV (OSIS <q who=\"Jesus\">),",
        f"# source sha256 {hashlib.sha256(data).hexdigest()}. Hand edits are fine; fix a verse here.",
    ]
    n = 0
    for ref in sorted(osis, key=order.__getitem__):
        for a, b in spans_for(osis[ref], raw[ref]):
            lines.append(f"{ref}\t{a}\t{b}")
            n += 1
    jk.atomic_write_text(args.out, "\n".join(lines) + "\n")
    print(f"{len(osis)} verses, {n} spans -> {args.out}")


if __name__ == "__main__":
    main()

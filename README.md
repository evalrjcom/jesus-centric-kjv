# Jesus-Centric KJV (v2.11.0)

Independent modernization and Jesus-centric markup of the public-domain King James Version.

## Features
- Lexical modernization of archaic language
- LORD / GOD in all caps
- Name Jesus forced to JESUS
- [JESUS] markers on configured titles and (contextually) pronouns
- GitHub Pages searchable viewer organized by books, with **JESUS**, **LORD**, and **GOD** highlighted in red
- Words of JESUS in *red italics* inside quotation marks (the **Words** button turns them off)
- A **JESUS only** button highlights just the words marked `[JESUS]` (HE/HIM/HIS/HIMSELF and titles); LORD and GOD stay plain, and the choice is remembered
- Tap a capitalized HE / HIM / HIS to see why it was capitalized (the referent, the confidence and the rule or hand-review note). The reasons come from `docs/pronoun_why.json`, which the processor writes next to the text (`--pronoun-why-json PATH`, `--no-pronoun-why`); the viewer works without it
- Suggest-a-change button that opens a pre-filled Issue (with the selected verse reference and text)
- Type a reference (`John 3:16`, `1 cor 13:4-7`, `ps 23`) in the search box and press Enter to jump there; `/` focuses search, `Esc` clears a selection
- Search ignores `[JESUS]` markers, so `he will draw near` finds `HE[JESUS] will draw near`
- GitHub Action that regenerates the processed text on changes to the processor

## Usage
```bash
# Default: read docs/TEXT-PCE.txt, write docs/jesus_centric_kjv_all66.txt
python3 jesus_centric_kjv_processor.py

# Choose the output, or the PCE source (local path or URL)
python3 jesus_centric_kjv_processor.py out.txt
python3 jesus_centric_kjv_processor.py --source path/or/url/TEXT-PCE.txt out.txt

# Still supported: explicit input and output (a PCE file, or a legacy "BOOK / C:V: text" file)
python3 jesus_centric_kjv_processor.py input_kjv.txt output.txt
```

Options:
- `--italics strip|keep|html`: PCE marks translator-supplied words with `[ ]` (printed in italics). The default, `strip`, keeps the words and drops the brackets. `keep` leaves the brackets, which can be confused with `[JESUS]` markers. `html` wraps them in `<i>…</i>`, which the viewer renders as italics.
- `--titles-json FILE`: Psalm titles and epistle colophons (`<<…>>` in PCE) are kept out of the verse text. Use this to save them as JSON metadata.
- `--timeout SECONDS`: download timeout when the source is fetched from a URL (default 30, max 600).
- `--sha256 HEX`: require the source bytes to have this SHA-256 (recommended with a URL `--source`).
- `--strict-titles`: add `[JESUS]` to Word / Lamb / Christ / Messiah / Son of Man / Son of God only where the KJV capitalizes the title (for example the Lamb in Revelation, not "a lamb of the first year" in Numbers). Off by default, so the published text is unchanged.
- `--debug`: show a full traceback on error. `--version`: print the processor version.
- `--swaps PATH`: TSV of word swaps, one `old<TAB>new` pair per line (default: `swaps.tsv` next to the script). `#` comments and blank lines are allowed.
- `--write-replacements-md [PATH]`: regenerate `REPLACEMENTS.md` from the swaps file and exit.
- `--types PATH`: TSV of per-verse `[JESUS]` markers (default: `jesus_types.tsv` next to the script).
- `--write-types-md [PATH]`: regenerate `JESUS_TYPES.md` from the types file and exit.

## Word swaps
Lexical modernization rules live in `swaps.tsv` (one `old<TAB>new` pair per line; `#` comments and blank lines are allowed). You can edit them locally or in the GitHub file editor.

**Local:** edit `swaps.tsv`, regenerate the documentation table, then commit and push both files:

```bash
python3 jesus_centric_kjv_processor.py --write-replacements-md
```

**On GitHub:** edit only `swaps.tsv` in the browser and commit to `main`. CI regenerates `REPLACEMENTS.md` and the processed text, runs the tests, and commits any updates.

Context rules that are not simple word pairs (currently the verb `art` → `are`) stay in the Python script. The full table and the `art` rule are in `REPLACEMENTS.md`. These swaps are kept in a separate file until a final Bible translation version is settled.

## Jesus-type markers
Besides the general `[JESUS]` rules (Word, Lamb, Christ, Messiah, Son of Man, Son of God), `jesus_types.tsv` lists one verse per theme of the "books of the Bible reveal Christ" chart, with the word that points to Him (for example `her seed` in Gen 3:15 becomes `her seed[JESUS]`). Columns: `ref`, `target`, `occurrence`, `match` (strong, moderate or weak) and `theme`. A target that is not found in its verse fails the run, and a word that already carries `[JESUS]` is left alone. The generated table is in `JESUS_TYPES.md`; regenerate it with `python3 jesus_centric_kjv_processor.py --write-types-md`, or just edit `jesus_types.tsv` in the browser and let CI do it.

## Divine pronouns (HE / HIM / HIS / HIMSELF, with [JESUS])
When `he`, `him`, `his` or `himself` refers to GOD (the LORD, GOD, the Father), JESUS or the Holy Spirit, the processor writes it in capitals, `HE` / `HIM` / `HIS` / `HIMSELF`, like the NKJV does and like GOD, LORD and JESUS. Only pronouns that refer to JESUS also get the marker: `HE[JESUS]`, `HIM[JESUS]`, `HIS[JESUS]`, `HIMSELF[JESUS]`. For example Gen 1:5 "the darkness HE called Night" (GOD) and Joh 1:3 "All things were made by HIM[JESUS]" (the Word). Since v1.4.0; before, every divine pronoun was `He[JESUS]`. `--pronoun-mark all` puts the marker back on every divine pronoun. `his` and `himself` are included since v1.6.0; `--pronoun-forms he,him` limits the forms. The Gospels were reviewed by hand: about 1,560 override rows in `divine_pronouns.tsv` settle pronouns the heuristic left ambiguous (Matthew to Revelation, plus the Messianic and prophetic passages since v2.1.0). Since v1.7.0 New Testament place names (Galilee, Jordan, Jerusalem …) no longer break a pronoun chain, and an `include` override passes JESUS on to the pronouns after it. In the Old Testament (outside Psalms and Job) a divine name in an earlier verse no longer decides alone, and "he goats" is never a pronoun (v2.0.0). Pronouns it still cannot place stay lowercase and are listed in the `--pronoun-review` CSV. The logic is in `divine_pronouns.py`: a pronoun takes the nearest earlier singular antecedent in the same verse or up to two verses back, with grammar checks (for example "JESUS said to him" keeps `him` lowercase, and since v1.4.2 a `he` that opens a sentence follows that sentence's main subject, not a divine name in a relative clause: Gen 3:1 "the beast … which the LORD GOD had made. And he said" is the serpent). It is tuned for precision, so unclear cases stay lowercase.

Fix a verse with a row in `divine_pronouns.tsv` (tab-separated `ref`, `word`, `occurrence`, action, optional note). Actions: `include` = HE[JESUS] (refers to JESUS, e.g. a Messianic prophecy), `divine` = HE without the marker (GOD the Father or the Holy Spirit), `exclude` = lowercase, for example `Heb 4:8	he	1	exclude	JESUS here is Joshua`. Edit it in the browser or locally; a row that matches no he/him fails the run. Options: `--pronouns PATH`, `--pronoun-mark jesus|all`, `--pronoun-forms he,him,his,himself`, `--no-divine-pronouns`, and `--pronoun-review PREFIX` (writes `PREFIX.md` and `PREFIX.csv` with every change and every ambiguous case; the CSV's `jesus_marker` column shows which got [JESUS]).

If `docs/TEXT-PCE.txt` is missing, the script downloads it from
`https://raw.githubusercontent.com/evalrjcom/jesus-centric-kjv/main/docs/TEXT-PCE.txt`.
Every load is validated: 66 books, 1,189 chapters and 31,102 verses, in canonical order with no duplicates. The script exits with an error if any check fails.

Tests: `python3 -m pytest -q tests` (includes `tests/golden_pronouns.tsv`, 150 hand-pinned verses: a rule change that flips any of them fails the test until the golden file is updated on purpose)

Viewer tests (headless Chromium; CI runs them in the `viewer` job and uploads screenshots of failures):

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m playwright install --with-deps chromium
python3 -m pytest -q tests_browser
```

A full run takes about 12 seconds (the swap pass is one combined regex). Output files are written atomically, so an interrupted run never leaves a half-written text.

## Rule suggestions → pull requests
Anyone can **add, change or remove** a word swap, a Jesus-type marker or a divine-pronoun fix with the **Rule suggestion** issue form (the viewer's *Suggest* button opens it with the selected verse filled in). `.github/workflows/rule-suggestion-pr.yml` then:

1. checks the suggestion (`tools/suggestion_to_rule.py`): one verse, the target or pronoun really is in that verse, the swap word occurs in the KJV, no duplicates, and no tabs, line breaks or leading `#` that could inject extra rows;
2. makes the edit: **Add** appends a row (an existing key is rejected with a hint to use Change); **Change** rewrites the matching row in place, keeping any field left empty; **Remove** deletes it. Rows are matched by key: the old word for a swap, verse + target + occurrence for a marker, verse + he/him + occurrence for a pronoun override. A rule that does not exist, a change that changes nothing, and removing a book's only Jesus-type marker are rejected. Comments and row order are kept;
3. regenerates `REPLACEMENTS.md` / `JESUS_TYPES.md`, runs the tests and the processor;
4. opens (or updates) a pull request from `rule-suggestion/issue-N` that shows the old and new row and every verse whose text changes, and links it on the issue. If the suggestion is invalid, the bot explains why on the issue instead.

Suggestions from owners, members and collaborators are built right away. Anyone else's wait until a maintainer adds the `rule-approved` label; if the author edits the issue afterwards, the maintainer re-applies the label to rebuild. Every PR still needs a human merge.

One-time setup:

```bash
gh label create rule-suggestion --color 1d76db --description "Suggested rule (issue form)"
gh label create rule-approved  --color 0e8a16 --description "Maintainer: let the bot open a PR"
```

Then enable *Settings → Actions → General → Allow GitHub Actions to create and approve pull requests*. PRs opened with the default token do not start other workflows; add a fine-grained token as the `RULES_BOT_TOKEN` secret (contents and pull requests: write) if you want the normal CI to run on them too (the bot already runs the tests and the processor before opening the PR).

Run the converter locally: `python3 tools/suggestion_to_rule.py apply --body-file issue.md --issue 42`.

## Words of JESUS (red letter)
The viewer shows everything JESUS says in red italics, inside quotation marks: *“Truly, truly, I say to you…”*.
Narration stays plain ("JESUS answered and said to him,"). A speech that runs over several verses, such as the
Sermon on the Mount (Mt 5:3–7:27), opens with “ at its first verse and closes with ” at its last verse. When a
speech runs into the next chapter, each chapter gets its own pair. Supplied KJV words inside the speech are set
upright. The **Words** button turns this on or off, and **Red only** also lists verses with words of JESUS.

- `red_letter.tsv` holds the spans: `ref`, `start`, `end` (1-based word numbers in the PCE verse, inclusive;
  several rows per verse are allowed). It was generated by `tools/build_red_letter.py` from the public-domain
  [eBible.org KJV](https://github.com/seven1m/open-bibles) (`eng-kjv.osis.xml`, `<q who="Jesus">` markup):
  2,081 spans in 2,066 verses, in the Gospels, Acts, 1 & 2 Corinthians, 1 Timothy and Revelation. Fix a verse by
  editing its row.
- The processor maps the spans onto the modernized text (swaps can change the number of words, e.g. *thence* →
  *from there*) and writes `docs/red_letter.json` next to the output: `--red-letter TSV`, `--red-letter-json PATH`,
  `--no-red-letter`. The text file itself is unchanged, and copy / share / search are not affected.
- Rebuild from the OSIS source (overwrites hand edits): `python3 tools/build_red_letter.py --osis eng-kjv.osis.xml`

## Viewer (GitHub Pages)
The processed text is served from the `/docs` folder.

**To enable GitHub Pages:**
1. Go to repository Settings → Pages
2. Source: Deploy from a branch
3. Branch: `main` / folder: `/docs`
4. Save

The site will be available at `https://evalrjcom.github.io/jesus-centric-kjv/`.

The GitHub Action (`.github/workflows/process-kjv.yml`) automatically:
- Regenerates `REPLACEMENTS.md` from `swaps.tsv` and `JESUS_TYPES.md` from `jesus_types.tsv`
- Runs the tests
- Reads the Pure Cambridge Edition text from `docs/TEXT-PCE.txt`
- Runs the processor
- Commits the updated `docs/jesus_centric_kjv_all66.txt`, `docs/red_letter.json`, `REPLACEMENTS.md` and `JESUS_TYPES.md` when they change (or on manual workflow run)
- Comments on new/edited issues

Trigger the workflow manually from the Actions tab if you want to regenerate the text immediately.

## Source text and attribution
The source text is the **Pure Cambridge Edition (PCE)** of the King James Bible, from
[Bible Protector](https://www.bibleprotector.com). The repo copy is `docs/TEXT-PCE.txt` (the original Windows-1252 file, also in `docs/TEXT-PCE.zip`).
It is used as published: its spelling, punctuation and curly apostrophes are kept. Only the modernization and markup rules above are applied.
Thanks to bibleprotector.com for preparing and distributing the PCE text. The words-of-JESUS spans come from the public-domain eBible.org KJV (via seven1m/open-bibles).

Earlier versions used the takelley1/plaintext-bible-kjv files. `docs/crosscheck-report.md` compares that text with PCE.

## Viewer layout (v2.11.0)

The header is compact: title, book search, chapter picker with previous/next buttons, and search. Everything else (Words of JESUS, Red verses only, JESUS only, light/dark mode, red color, text size, reading width, Suggest a correction) is in the **Display** panel. On a phone the header is three short rows and the panel opens full width. Press `[` and `]` to step between chapters (it continues into the neighbouring book); `Esc` closes the panel.

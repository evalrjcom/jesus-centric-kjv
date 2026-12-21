"""Headless-browser checks for the GitHub Pages viewer (docs/index.html).  Version: 2.11.0

Kept out of tests/ because it needs Playwright and Chromium:
  python3 -m pip install 'playwright>=1.45,<2' pytest && python3 -m playwright install --with-deps chromium
  python3 -m pytest -q tests_browser
Screenshots of failing tests go to $VIEWER_ARTIFACTS (default: tests_browser/artifacts).
"""
import functools
import http.server
import os
import threading
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
ARTIFACTS = Path(os.environ.get("VIEWER_ARTIFACTS", Path(__file__).parent / "artifacts"))

# Is the target verse inside the scroll pane? Returns [top offset, pane height] or null.
POS_JS = """sel => { const e = document.querySelector(sel); if (!e) return null;
  const c = document.getElementById('verses').getBoundingClientRect(), r = e.getBoundingClientRect();
  return [Math.round(r.top - c.top), Math.round(c.height)]; }"""


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture(scope="session")
def base_url():
    handler = functools.partial(_QuietHandler, directory=str(DOCS))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


@pytest.fixture(scope="session")
def browser():
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, base_url, request):
    ctx = browser.new_context(viewport={"width": 1200, "height": 800})
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: m.type == "error" and pg.errors.append(m.text))
    pg.base = base_url
    yield pg
    if getattr(request.node, "rep_call", None) is not None and request.node.rep_call.failed:
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(ARTIFACTS / f"{request.node.name}.png"), full_page=True)
    ctx.close()


def open_at(page, hash_=""):
    page.goto(page.base + hash_)
    page.wait_for_function("document.querySelectorAll('.verse').length > 0")
    page.wait_for_timeout(400)   # let the measuring pass settle


def settle(page):
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    page.wait_for_timeout(120)


def search(page, text):
    page.fill("#search", text)
    page.press("#search", "Enter")
    page.wait_for_timeout(300)


def test_loads_without_console_errors(page):
    open_at(page)
    assert page.text_content("#bookTitle") == "GENESIS"
    assert page.evaluate("books.length") == 66
    assert page.evaluate("books.reduce((n, b) => n + b.verses.length, 0)") == 31102
    assert page.errors == []


def test_deep_link_centers_and_flashes_verse(page):
    open_at(page, "#John/3/16")
    assert page.text_content("#bookTitle") == "JOHN"
    assert page.get_attribute(".verse.flash", "data-ref") == "3:16"
    top, height = page.evaluate(POS_JS, ".verse.flash")
    assert 0 <= top <= height, "flashed verse is outside the pane"
    assert page.evaluate("location.hash") == "#John/3/16"


def test_jesus_markers_fully_red(page):
    open_at(page, "#John/3/16")
    assert page.evaluate("[...document.querySelectorAll('.divine')].some(s => s.textContent === '[JESUS]')")


def test_long_chapter_jump_lands_on_last_verse(page):
    open_at(page, "#Ps/119/176")
    assert page.get_attribute(".verse.flash", "data-ref") == "119:176"
    top, height = page.evaluate(POS_JS, ".verse.flash")
    assert 0 <= top <= height
    assert page.eval_on_selector("#chapterJump", "e => e.value") == "119"


@pytest.mark.parametrize("viewport", [(1200, 800), (390, 760)], ids=["desktop", "mobile"])
def test_virtual_rows_contiguous_and_cover_viewport(browser, base_url, viewport):
    ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
    pg = ctx.new_page()
    pg.base = base_url
    open_at(pg, "#Ps/1")
    total = pg.evaluate("document.getElementById('verses').scrollHeight")
    problems = []
    for y in list(range(0, total, max(1, total // 12))) + [total]:
        pg.evaluate("y => { document.getElementById('verses').scrollTop = y; }", y)
        settle(pg)
        r = pg.evaluate("""() => {
          const v = document.getElementById('verses'), c = v.getBoundingClientRect();
          const rows = [...document.querySelectorAll('.vi')];
          let gaps = 0;
          for (let i = 1; i < rows.length; i++) {
            if (Math.abs(rows[i - 1].getBoundingClientRect().bottom - rows[i].getBoundingClientRect().top) > 1) gaps++;
          }
          const hit = yy => { const e = document.elementFromPoint(c.left + 60, yy); return !!(e && e.closest('.vi')); };
          // at the very end of a book the pane bottom is the window's padding, not a row
          const atEnd = +rows[rows.length - 1].dataset.vi === items.length - 1;
          return { gaps, top: hit(c.top + 20), bottom: atEnd || hit(c.bottom - 20), y: v.scrollTop };
        }""")
        if r["gaps"] or not r["top"] or not r["bottom"]:
            problems.append(r)
    ctx.close()
    assert problems == []


def test_scrolling_reaches_last_verse_of_psalms(page):
    open_at(page, "#Ps/1")
    for _ in range(4):   # heights converge as rows get measured
        page.evaluate("() => { const v = document.getElementById('verses'); v.scrollTop = v.scrollHeight; }")
        settle(page)
    assert page.locator('.verse[data-ref="150:6"]').count() == 1
    top, height = page.evaluate(POS_JS, '.verse[data-ref="150:6"]')
    assert 0 <= top <= height


def test_search_ignores_jesus_markers(page):
    open_at(page)
    search(page, "he will draw near")
    assert page.text_content("#status") == "1 match"
    assert "HE" in page.inner_text("mark")   # CHANGED v1.4.0: divine pronouns are uppercase


def test_partial_search_keeps_divine_highlight(page):
    open_at(page)
    search(page, "jesus wept")
    assert page.text_content("#status") == "1 match"
    assert page.evaluate("!!document.querySelector('mark .divine, .divine mark')")


def test_reference_jump_selects_range(page):
    open_at(page)
    search(page, "1 cor 13:4-7")
    assert page.text_content("#bookTitle") == "1 CORINTHIANS"
    assert page.evaluate("location.hash") == "#1Cor/13/4-7"
    assert page.locator(".verse.selected").count() == 4


def test_plain_search_ending_in_number_does_not_jump(page):
    open_at(page)
    search(page, "the 1")
    assert page.text_content("#bookTitle") == "Search results"


def test_suggest_opens_prefilled_issue_form(page):
    open_at(page, "#John/3/16")
    page.click('.verse[data-ref="3:16"] .verse-text')
    href = page.get_attribute("#suggest", "href")
    assert "template=rule-suggestion.yml" in href
    assert "ref=John+3%3A16" in href and "current_text=" in href


def test_loads_when_storage_is_blocked(browser, base_url):
    ctx = browser.new_context()
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.add_init_script("Object.defineProperty(window, 'localStorage', "
                       "{ get() { throw new DOMException('denied', 'SecurityError'); } })")
    pg.goto(base_url)
    pg.wait_for_function("document.querySelectorAll('.verse').length > 0")
    assert pg.text_content("#bookTitle") == "GENESIS"
    assert errors == []
    ctx.close()


def test_missing_text_shows_message(browser, base_url):
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.route("**/jesus_centric_kjv_all66.txt", lambda r: r.fulfill(status=404, body="nope"))
    pg.goto(base_url)
    pg.wait_for_function("document.getElementById('status').textContent.length > 0")
    assert "not found" in pg.text_content("#status")
    ctx.close()


def test_divine_pronouns_highlighted(page):
    # NEW v1.4.0: HE / HIM without [JESUS] (Gen 1:5, GOD) are highlighted like GOD; the Psalm 119
    # acrostic letter "HE." (119:33) is not a pronoun and stays plain.
    open_at(page, "#Gen/1/5")
    html = page.inner_html('.verse[data-ref="1:5"]')
    assert '>HE</span> called Night' in html and 'class="divine' in html
    open_at(page, "#Ps/119/33")
    html = page.inner_html('.verse[data-ref="119:33"]')
    assert '>HE</span>' not in html and "HE." in html


def test_share_sends_the_link_once(page):
    # NEW v1.4.1: the share sheet showed two link previews because the URL was in both `text` and `url`.
    page.add_init_script("""
        window.__shared = [];
        navigator.share = (d) => { window.__shared.push(d); return Promise.resolve(); };
    """)
    open_at(page, "#Gen/1/1")
    page.evaluate("""() => {
        const v = document.querySelector('.verse[data-ref="1:1"]');
        v.querySelector('.verse-act[data-act="share"]').click();
    }""")
    d = page.evaluate("window.__shared[0]")
    assert "Gen" in d["url"]
    assert d["url"] not in d["text"] and "http" not in d["text"]
    assert d["text"].startswith("\u201CIn the beginning GOD created")


# ---- v1.5.0: words of JESUS ---------------------------------------------------------------------------
def test_words_of_jesus_red_italic_in_quotes(page):
    open_at(page, "#John/3/3")
    v = page.locator('.verse[data-ref="3:3"] .verse-text')
    html = v.inner_html()
    assert html.index('class="jq jq-o"') < html.index('<span class="jw">Truly, truly')
    assert html.rstrip().endswith('<span class="jq jq-c" aria-hidden="true"></span>')
    jw = v.locator(".jw").first
    assert jw.evaluate("e => getComputedStyle(e).fontStyle") == "italic"
    red = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--red').trim()")
    assert jw.evaluate("e => getComputedStyle(e).color") == page.evaluate(
        "c => { const d = document.createElement('div'); d.style.color = c; document.body.append(d);"
        " const x = getComputedStyle(d).color; d.remove(); return x; }", red)
    # the quotation marks come from CSS, so the verse text itself is unchanged
    assert v.evaluate("e => e.textContent").startswith("JESUS answered and said to him, Truly")
    assert v.locator(".jq-o").evaluate("e => getComputedStyle(e, '::before').content") == '"\u201c"'


def show_display(page):
    """v2.11.0: the toggles live in the Display panel; open it if it is closed."""
    if page.is_hidden("#displayPanel"):
        page.click("#displayBtn")
        page.wait_for_selector("#displayPanel", state="visible")


def test_words_toggle_and_persistence(page):
    open_at(page, "#Mark/5/41")
    sel = '.verse[data-ref="5:41"]'
    assert page.inner_html(sel).count('class="jw"') == 3
    show_display(page)
    page.click("#wordsToggle")
    assert 'class="jw"' not in page.inner_html(sel)
    assert page.get_attribute("#wordsToggle", "aria-pressed") == "false"
    page.reload()
    page.wait_for_selector(sel)
    assert 'class="jw"' not in page.inner_html(sel)          # remembered
    show_display(page)
    page.click("#wordsToggle")
    assert page.inner_html(sel).count('class="jw"') == 3


def test_viewer_works_without_red_letter_file(page):
    page.route("**/red_letter.json", lambda r: r.fulfill(status=404, body="nope"))
    open_at(page, "#John/3/3")
    assert 'class="jw"' not in page.inner_html('.verse[data-ref="3:3"]')
    assert page.is_hidden("#wordsToggle")


def test_his_and_himself_are_highlighted():
    """v1.6.0: the viewer's highlight regex covers HIS and HIMSELF as well as HE / HIM."""
    import re
    html = open(__import__("pathlib").Path(__file__).resolve().parent.parent / "docs" / "index.html", encoding="utf-8").read()
    m = re.search(r"const DIVINE_RE = /(.*)/g;", html)
    assert m and "HIS" in m.group(1) and "HIMSELF" in m.group(1)


def test_jesus_only_toggle(page):
    # NEW v2.8.0: "JESUS only" keeps [JESUS]-marked words highlighted and un-highlights LORD / GOD / plain HE
    open_at(page, "#Gen/1/5")
    sel = '.verse[data-ref="1:5"]'
    assert '>HE</span>' in page.inner_html(sel)
    show_display(page)
    page.click("#jesusToggle")
    assert page.get_attribute("#jesusToggle", "aria-pressed") == "true"
    assert 'class="divine"' not in page.inner_html(sel)
    open_at(page, "#John/1/1")
    html = page.inner_html('.verse[data-ref="1:1"]')
    assert '>[JESUS]</span>' in html and 'class="divine">GOD' not in html
    page.reload()
    page.wait_for_selector('.verse[data-ref="1:1"]')
    assert page.get_attribute("#jesusToggle", "aria-pressed") == "true"      # remembered
    show_display(page)
    page.click("#jesusToggle")
    assert 'class="divine">GOD' in page.inner_html('.verse[data-ref="1:1"]')


def test_tap_pronoun_shows_why(page):
    # NEW v2.10.0: a capitalized pronoun carries its reason (from pronoun_why.json) and shows it on tap
    open_at(page, "#Gen/1/5")
    sel = '.verse[data-ref="1:5"] .has-why'
    page.wait_for_selector(sel)
    assert "GOD" in page.get_attribute(sel, "data-why")
    page.click(sel)
    page.wait_for_selector("#toast.show")
    assert "GOD" in page.inner_text("#toast")
    open_at(page, "#Gen/1/1")                       # a verse without a pronoun has no why spans
    assert page.query_selector('.verse[data-ref="1:1"] .has-why') is None


def test_viewer_works_without_pronoun_why_file(page):
    page.route("**/pronoun_why.json", lambda route: route.fulfill(status=404, body="nope"))
    page.reload()
    open_at(page, "#Gen/1/5")
    html = page.inner_html('.verse[data-ref="1:5"]')
    assert '>HE</span>' in html and "has-why" not in html


def test_display_panel_opens_closes_and_keeps_focus(page):
    # NEW v2.11.0
    open_at(page, "#John/3/16")
    assert page.is_hidden("#displayPanel")
    page.click("#displayBtn")
    assert page.is_visible("#displayPanel") and page.get_attribute("#displayBtn", "aria-expanded") == "true"
    page.keyboard.press("Escape")
    assert page.is_hidden("#displayPanel") and page.get_attribute("#displayBtn", "aria-expanded") == "false"
    assert page.evaluate("document.activeElement && document.activeElement.id") == "displayBtn"
    page.click("#displayBtn")
    page.click(".verse[data-ref='3:16'] .verse-text")          # a click outside closes it
    assert page.is_hidden("#displayPanel")


def test_chapter_stepper_and_keys(page):
    # NEW v2.11.0: next/prev chapter, across a book boundary, and the [ ] keys
    open_at(page, "#John/3/1")
    page.click("#nextChap")
    page.wait_for_function("document.getElementById('chapterJump').value === '4'")
    page.click("#prevChap")
    page.wait_for_function("document.getElementById('chapterJump').value === '3'")
    page.keyboard.press("]")
    page.wait_for_function("document.getElementById('chapterJump').value === '4'")
    open_at(page, "#John/21/1")
    page.click("#nextChap")                                      # John 21 is the last chapter: on to Acts 1
    page.wait_for_function("document.getElementById('bookTitle').textContent === 'ACTS'")
    assert page.input_value("#chapterJump") == "1"
    page.click("#prevChap")                                      # and back to John 21
    page.wait_for_function("document.getElementById('bookTitle').textContent === 'JOHN'")
    assert page.input_value("#chapterJump") == "21"


def test_mobile_header_is_compact(browser, base_url):
    # NEW v2.11.0: the reading area gets most of a phone screen
    ctx = browser.new_context(viewport={"width": 390, "height": 780}, is_mobile=True, has_touch=True)
    pg = ctx.new_page()
    pg.goto(base_url + "#John/3/16")
    pg.wait_for_selector(".verse")
    assert pg.evaluate("document.querySelector('header').getBoundingClientRect().height") < 190
    assert pg.is_visible("#displayBtn") and pg.is_hidden("#jesusToggle")
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")   # no sideways scroll
    ctx.close()

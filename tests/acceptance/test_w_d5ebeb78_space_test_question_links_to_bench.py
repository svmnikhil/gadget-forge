"""W-d5ebeb78, roadmap step 15: a question about the Space test points to its button.

On the Swarm page, a question card whose headline mentions the Space test carries a link 'Open the bench page'
that lands on the 'Run the Space test' button of the bench page. The card keeps its choices and its note box.
Questions about anything else get no such link.

The first test reads the pages as text and runs anywhere. The rest run the page's own script in node, fed what
swarm.views.overview() really says, and read the cards it draws; they are skipped where node is missing.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import mongomock
import pytest

from swarm import queue, views

REPO = Path(__file__).resolve().parents[2]
STATIC = REPO / "api" / "static"
PAGE = STATIC / "swarm.html"
BENCH = STATIC / "bench.html"
TARGET = "/bench.html#space-test-run"
LINK = re.compile(r"""<a\b[^>]*\bhref=["']/bench\.html#space-test-run["'][^>]*>\s*Open the bench page\s*</a>""", re.I)
ANY_BENCH = re.compile(r"""href=["']/bench\.html""", re.I)
STATUS = {"enabled": False, "canStart": True, "current": None, "gate": {}, "turnsToday": 0, "maxTurnsPerDay": 40}
OPTIONS = [{"label": "It finished", "means": "The numbers are read and one is proposed."},
           {"label": "Some calls failed", "means": "The failing ones are corrected first."},
           {"label": "I cannot run it", "means": "You are asked what stopped it."}]

# A page with no browser: every element asked for exists and remembers what was put in it.
HARNESS = r"""
(() => {
  const fs = require('fs'), vm = require('vm');
  const DATA = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  const els = {};
  const el = id => els[id] || (els[id] = {id, innerHTML: '', textContent: '', value: '', hidden: false, className: '',
    disabled: false, open: false, tagName: 'DIV', style: {}, dataset: {},
    classList: {add() {}, remove() {}, toggle() {}, contains() { return false }},
    addEventListener() {}, setAttribute() {}, removeAttribute() {}, focus() {},
    querySelector() { return null }, querySelectorAll() { return [] }});
  const body = el('__body'); body.tagName = 'BODY';
  globalThis.window = globalThis;
  globalThis.addEventListener = () => {};
  globalThis.document = {getElementById: el, activeElement: body, body, addEventListener() {},
    querySelector() { return null }, querySelectorAll() { return [] }};
  globalThis.location = {href: '/swarm.html', pathname: '/swarm.html', hash: '', search: ''};
  globalThis.confirm = () => true;
  globalThis.prompt = () => '';
  globalThis.setInterval = () => 0;
  globalThis.fetch = async url => {
    const u = String(url), d = u === '/swarm' ? DATA : u.startsWith('/secrets/') ? {set: false} : {};
    return {ok: true, status: 200, json: async () => d, text: async () => JSON.stringify(d)};
  };
  vm.runInThisContext(fs.readFileSync(process.argv[3], 'utf8'), {filename: 'swarm-page.js'});
  setTimeout(() => {
    const out = {};
    for (const k in els) out[k] = String(els[k].innerHTML || '');
    process.stdout.write(JSON.stringify(out));
    process.exit(0);
  }, 300);
})();
"""

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the page's script")


def _page_script():
    """The page's own script: inline blocks, and any script file it loads from api/static."""
    parts = []
    for attrs, inline in re.findall(r"<script([^>]*)>(.*?)</script>", PAGE.read_text(), re.S):
        src = re.search(r"""src=["']([^"']+)["']""", attrs)
        if not src:
            parts.append(inline)
        elif not re.match(r"(https?:)?//", src.group(1)):
            parts.append((STATIC / src.group(1).split("?")[0].lstrip("/")).read_text())
    return "\n;\n".join(parts)


def _ask(db, text, with_choices=True):
    card = {"headline": text, "options": OPTIONS, "recommended": 0, "because": "It is the usual case."}
    return queue.question(db, text, "Choose the picture maker from the numbers.", card=card if with_choices else None)["_id"]


def _draw(tmp_path, *asks):
    """Run the page against a queue holding these questions (text, with_choices). Returns {id: that card's html}."""
    db = mongomock.MongoClient().forge
    ids = [_ask(db, text, choices) for text, choices in asks]
    overview = views.overview(db, dict(STATUS))
    assert {d["id"] for d in overview["decisions"]} == set(ids) and all(d["kind"] == "question" for d in overview["decisions"])
    (tmp_path / "data.json").write_text(json.dumps(overview, default=str))
    (tmp_path / "page.js").write_text(_page_script())
    (tmp_path / "harness.cjs").write_text(HARNESS)
    p = subprocess.run(["node", str(tmp_path / "harness.cjs"), str(tmp_path / "data.json"), str(tmp_path / "page.js")],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, f"the page's script did not run:\n{p.stderr[-1500:]}"
    cards = re.split(r'(?=<div class="card\b)', json.loads(p.stdout).get("decisions", ""))
    out = {}
    for i in ids:
        mine = [c for c in cards if f"note-{i}" in c]
        assert len(mine) == 1, f"the card for {i} was not drawn once, with its note box"
        out[i] = mine[0]
    return ids, out


def test_the_swarm_page_knows_the_way_to_the_space_test_button_and_the_button_is_there():
    assert TARGET in PAGE.read_text(), f"the Swarm page has no link to {TARGET}"
    assert 'id="space-test-run"' in BENCH.read_text(), "the bench page has lost its 'Run the Space test' button"
    assert "/bench.html#hf-token" in PAGE.read_text(), "the token card lost its link to the token field"


@needs_node
def test_a_question_about_the_space_test_links_to_its_button_and_keeps_its_choices(tmp_path):
    (i,), cards = _draw(tmp_path, ("Has the Space test on the Bench page finished?", True))
    html = cards[i]
    assert LINK.search(html), f"the card has no 'Open the bench page' link to {TARGET}:\n{html}"
    assert len(LINK.findall(html)) == 1, "the link is drawn more than once"
    for n, o in enumerate(OPTIONS):
        assert o["label"] in html and f"answer('{i}',{n})" in html, f"the card lost its choice '{o['label']}'"
    assert re.search(r"<\s*input\b[^>]*note-" + re.escape(i), html), "the card lost its box for an answer in your own words"
    assert f"answer('{i}',null)" in html, "the card lost its 'Send my answer' button"


@needs_node
def test_the_mention_is_found_whatever_the_letter_case_and_before_the_choices_are_written(tmp_path):
    (lower, bare), cards = _draw(tmp_path, ("Did the space test run to the end?", True),
                                 ("Please run the Space Test and say how it went", False))
    assert LINK.search(cards[lower]), f"'space test' in small letters was not recognised:\n{cards[lower]}"
    assert LINK.search(cards[bare]), f"a question with no choices written yet got no link:\n{cards[bare]}"


@needs_node
def test_a_question_about_something_else_gets_no_bench_link(tmp_path):
    (other, ours), cards = _draw(tmp_path, ("Which printer should the first shell be sliced for?", True),
                                 ("Has the Space test finished?", True))
    assert not ANY_BENCH.search(cards[other]), f"a question that never mentions the Space test links to the bench page:\n{cards[other]}"
    assert OPTIONS[0]["label"] in cards[other] and f"answer('{other}',0)" in cards[other]
    assert LINK.search(cards[ours])

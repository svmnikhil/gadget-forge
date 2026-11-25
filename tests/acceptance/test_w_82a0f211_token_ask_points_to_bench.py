"""W-82a0f211, roadmap step 14: a token ask points to the bench page.

On the Swarm page, a stuck card for work that waits on a token offers no text box of its own and carries a
link to the bench page, where the token field is. Cards stuck for any other reason keep their note box.

The first two tests read the page as text and run anywhere. The rest run the page's own script in node, fed
what swarm.views.overview() really says, and read the cards it draws; they are skipped where node is missing.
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
ACC = {"test": "tests/acceptance/test_x.py", "environment": "unit", "source": "def test_x():\n    assert False\n"}
BENCH_LINK = re.compile(r"""<a\b[^>]*\bhref=["'](/bench\.html[^"']*)["']""", re.I)
TEXT_BOX = re.compile(r"<\s*(input|textarea)\b|contenteditable", re.I)
STATUS = {"enabled": False, "canStart": True, "current": None, "gate": {}, "turnsToday": 0, "maxTurnsPerDay": 40}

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


def _stuck_item(db, blocked_on, title):
    it = queue.create(db, title=title, element="shell", files=["scripts/m2a_space_test.py"], acceptance=dict(ACC))
    queue.block(db, it["_id"], blocked_on, "it cannot go on by itself")
    return it["_id"]


def _draw(tmp_path, *blocked_on):
    """Run the page against a queue holding one stuck item per reason. Returns (ids, the html of the stuck cards)."""
    db = mongomock.MongoClient().forge
    ids = [_stuck_item(db, on, f"work number {n} that is stuck") for n, on in enumerate(blocked_on)]
    overview = views.overview(db, dict(STATUS))
    assert [s["blockedOn"] for s in overview["stuck"]] and {s["id"] for s in overview["stuck"]} == set(ids)
    (tmp_path / "data.json").write_text(json.dumps(overview, default=str))
    (tmp_path / "page.js").write_text(_page_script())
    (tmp_path / "harness.cjs").write_text(HARNESS)
    p = subprocess.run(["node", str(tmp_path / "harness.cjs"), str(tmp_path / "data.json"), str(tmp_path / "page.js")],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, f"the page's script did not run:\n{p.stderr[-1500:]}"
    return ids, json.loads(p.stdout).get("stuck", "")


def test_the_swarm_page_links_to_the_bench_page_and_reads_what_an_item_is_blocked_on():
    html = PAGE.read_text()
    assert BENCH_LINK.search(html), "the Swarm page has no link to /bench.html"
    assert "blockedOn" in html, "the Swarm page never looks at what a stuck item is blocked on"


def test_the_link_lands_on_the_bench_page_where_the_token_field_is():
    link = BENCH_LINK.search(PAGE.read_text())
    assert link, "the Swarm page has no link to /bench.html"
    bench = BENCH.read_text()
    assert 'id="hf-token"' in bench, "the bench page has lost its token field"
    _, _, fragment = link.group(1).partition("#")
    if fragment:
        assert f'id="{fragment}"' in bench, f"the link points at #{fragment}, which is not on the bench page"


@needs_node
def test_a_card_waiting_on_a_token_has_no_text_box_and_a_link_to_the_bench_page(tmp_path):
    (item_id,), html = _draw(tmp_path, "secret")
    assert "work number 0 that is stuck" in html, "the stuck card was not drawn"
    assert not TEXT_BOX.search(html), f"a card waiting on a token still offers a text box:\n{html}"
    assert f"note-{item_id}" not in html
    assert BENCH_LINK.search(html), f"a card waiting on a token has no link to the bench page:\n{html}"
    assert html.lower().count("<button") >= 2 and "I have typed it in" in html and "Drop it" in html, \
        "the card lost its two buttons"


@needs_node
@pytest.mark.parametrize("blocked_on", ["director", "physical", "dependency", "budget"])
def test_a_card_stuck_for_another_reason_keeps_its_note_box(tmp_path, blocked_on):
    (item_id,), html = _draw(tmp_path, blocked_on)
    assert "work number 0 that is stuck" in html, "the stuck card was not drawn"
    box = re.search(r"<\s*input\b[^>]*>", html, re.I)
    assert box and f"note-{item_id}" in box.group(0), f"a card blocked on {blocked_on} lost its note box:\n{html}"
    assert html.lower().count("<button") >= 2


@needs_node
def test_side_by_side_only_the_token_card_goes_without_a_box(tmp_path):
    (physical, secret, director), html = _draw(tmp_path, "physical", "secret", "director")
    for n in range(3):
        assert f"work number {n} that is stuck" in html
    assert len(re.findall(r"<\s*(?:input|textarea)\b", html, re.I)) == 2, f"expected two note boxes, one per card not waiting on a token:\n{html}"
    assert f"note-{physical}" in html and f"note-{director}" in html and f"note-{secret}" not in html
    assert len(BENCH_LINK.findall(html)) >= 1

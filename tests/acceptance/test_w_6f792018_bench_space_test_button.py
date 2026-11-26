"""Acceptance for W-6f792018, roadmap step 15: the bench page runs the live Space test.

The page's own script is run in node against a stand-in server (no browser, no network); needs node.
Fixed here, all in api/static/bench.html:
  <button id="space-test-run">Run the Space test</button> in the page's HTML, after the token field and before
  'Part vendors'. The script sets its `disabled` property and answers a press by its onclick or a click listener.
  Everything the Space test shows is put by the script, through innerHTML or textContent, into elements whose
  ids start with "space-test"; one that should not be seen has `hidden` true.
  No token ({"set": false} from /secrets/hf-token): button disabled, the text shown says "token".
  A press sends one POST /space-test/run. While GET /space-test says "running" the word "running" is shown,
  and at no other time; the page keeps asking until the run is over.
  "finished" (after a press, or when the page opens): an <img> with src /space-test/contact_sheet.png, and a
  <table> with a <tr> per entry of "spaces": name, proportion error, outline overlap (two decimals), seconds,
  calls as "2 of 3" or "2/3"; a null number is never shown as null, undefined or NaN. Every failed call's
  call_error is shown. "failed": the error's type name is shown. The token is never put on the page.
The script runs as the body of one async function (no import statements); its timers last at most 5 ms.
"""
import html as htmllib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parents[2] / "api" / "static" / "bench.html"
TOKEN = "hf_MadeUpForTheBenchPageButton0123456789"
A, B = "one/Space-A", "two/Space-B"
ROWS = [{"space": A, "seed": 7, "ok": True, "proportion_error_pct": 12.0, "outline_overlap": 0.75, "seconds": 15.0,
         "call_ok": True, "call_error": None},
        {"space": A, "seed": 11, "ok": False, "proportion_error_pct": None, "outline_overlap": None, "seconds": 3.0,
         "call_ok": False, "call_error": "CallBroke", "error": "call failed: CallBroke"},
        {"space": B, "seed": 7, "ok": False, "proportion_error_pct": None, "outline_overlap": None, "seconds": 0.5,
         "call_ok": False, "call_error": "SpaceDown", "error": "call failed: SpaceDown"}]
SPACES = [{"space": A, "mean_proportion_error_pct": 12.0, "mean_outline_overlap": 0.75, "mean_seconds": 15.0,
           "calls_ok": 1, "calls": 2},
          {"space": B, "mean_proportion_error_pct": None, "mean_outline_overlap": None, "mean_seconds": None,
           "calls_ok": 0, "calls": 1}]
NEVER = {"state": "never_run", "error": None, "rows": [], "spaces": []}
FINISHED = {"state": "finished", "error": None, "rows": ROWS, "spaces": SPACES}
FAILED = {"state": "failed", "error": "SpaceBroke", "rows": [], "spaces": []}

HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const S = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), realTimeout = setTimeout, realInterval = setInterval;
const errors = [], els = {}, calls = [], server = {token: S.token, test: S.test};
process.on('unhandledRejection', e => errors.push(String((e && e.stack) || e)));
const text = v => String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;');
function el(id) {
  if (els[id]) return els[id];
  const e = els[id] = {id, html: '', value: '', hidden: false, disabled: false, src: '', style: {}, dataset: {},
    onclick: null, listeners: [], classList: {add() {}, remove() {}, toggle() {}, contains() { return false }},
    addEventListener(t, fn) { if (t === 'click') e.listeners.push(fn) }, setAttribute() {}, removeAttribute() {},
    focus() {}, querySelector() { return null }, querySelectorAll() { return [] }};
  Object.defineProperty(e, 'innerHTML', {get: () => e.html, set: v => { e.html = String(v == null ? '' : v) }});
  Object.defineProperty(e, 'textContent', {get: () => e.html.replace(/<[^>]*>/g, ' '), set: v => { e.html = text(v) }});
  return e;
}
function press(id) {
  const e = el(id), ev = {type: 'click', target: e, preventDefault() {}, stopPropagation() {}};
  if (e.disabled) return;
  if (typeof e.onclick === 'function') e.onclick(ev);
  for (const fn of e.listeners) fn(ev);
}
globalThis.fetch = async (url, opt) => {
  const method = String((opt || {}).method || 'GET').toUpperCase(), path = String(url).split('?')[0];
  calls.push(method + ' ' + String(url));
  let status = 200, d = {};
  if (path === '/secrets/hf-token') { if (method !== 'GET') server.token = method === 'PUT'; d = {set: server.token} }
  else if (path === '/space-test/run') {
    if (!server.token || server.test.state === 'running') { status = 409; d = {detail: 'Nothing was started.'} }
    else d = server.test = {state: 'running', error: null, rows: [], spaces: []};
  } else if (path === '/space-test') d = server.test;
  else if (path === '/bench') d = {boards: [], breadboards: [], printers: [], settings: {}, printer: {}};
  else if (path === '/toolchain') d = {summary: '', tools: []};
  else if (path === '/runner') d = {enabled: false, claude: false, spike: null};
  else if (path === '/vendors') d = {vendors: []};
  const body = JSON.stringify(d);
  return {ok: status < 300, status, json: async () => JSON.parse(body), text: async () => body};
};
globalThis.window = globalThis;
globalThis.addEventListener = () => {};
globalThis.document = {getElementById: el, body: el('__body'), hidden: false, visibilityState: 'visible',
  addEventListener() {}, querySelector() { return null }, querySelectorAll() { return [] }};
globalThis.location = {href: '/bench.html', pathname: '/bench.html', hash: '', search: ''};
globalThis.confirm = () => true;
globalThis.setTimeout = (fn, ms, ...a) => realTimeout(fn, Math.min(Number(ms) || 0, 5), ...a);
globalThis.setInterval = (fn, ms, ...a) => realInterval(fn, Math.max(1, Math.min(Number(ms) || 0, 5)), ...a);
el('space-test-run');
vm.runInThisContext('(async () => {\n' + fs.readFileSync(process.argv[3], 'utf8') + '\n})()')
  .catch(e => errors.push(String((e && e.stack) || e)));
(async () => {
  const snaps = {};
  for (const [op, arg, value] of S.steps) {
    if (op === 'wait') await new Promise(r => realTimeout(r, 400));
    else if (op === 'press') press(arg);
    else if (op === 'type') el(arg).value = value;
    else if (op === 'server') server.test = arg;
    else if (op === 'snap') {
      const o = snaps[arg] = {els: {}, calls: calls.slice()};
      for (const k in els) o.els[k] = {html: els[k].html, value: String(els[k].value), src: String(els[k].src),
        hidden: !!els[k].hidden || els[k].style.display === 'none', disabled: !!els[k].disabled};
    }
  }
  process.stdout.write(JSON.stringify({snaps, errors}), () => process.exit(0));
})();
"""

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the page's script")


def run_page(tmp_path, token, test, steps):
    """Open the page against the stand-in server and walk the steps. Returns the snapshots by name."""
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", BENCH.read_text(), re.S)
    (tmp_path / "page.js").write_text("\n;\n".join(scripts))
    (tmp_path / "scenario.json").write_text(json.dumps({"token": token, "test": test, "steps": steps}))
    (tmp_path / "harness.cjs").write_text(HARNESS)
    p = subprocess.run(["node", str(tmp_path / "harness.cjs"), str(tmp_path / "scenario.json"), str(tmp_path / "page.js")],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, f"the page's script did not run:\n{p.stderr[-1500:]}"
    out = json.loads(p.stdout)
    assert out["errors"] == [], "the page's script threw:\n" + "\n".join(out["errors"])[-1500:]
    return out["snaps"]


def shown(snap):
    """The HTML of every Space test element that is not hidden."""
    return "\n".join(e["html"] for k, e in sorted(snap["els"].items()) if k.startswith("space-test") and not e["hidden"])


def words(html):
    return " ".join(htmllib.unescape(re.sub(r"<[^>]*>", " ", html)).split())


def sheet_shown(snap):
    return bool(re.search(r"""<img\b[^>]*\bsrc=["']?/space-test/contact_sheet\.png""", shown(snap), re.I))


def posts(snap):
    return [c for c in snap["calls"] if c.startswith("POST /space-test/run")]


def the_results_are_shown(snap):
    assert sheet_shown(snap), f"the contact sheet picture is not shown:\n{shown(snap)[:1500]}"
    rows = [words(r) for r in re.findall(r"<tr\b.*?</tr\s*>", shown(snap), re.S | re.I)]
    a, b = ([r.replace(s, " ") for r in rows if s in r] for s in (A, B))
    assert len(a) == 1 and len(b) == 1, f"the table needs one row for each Space:\n{shown(snap)[:1500]}"
    a, b = a[0], b[0]
    assert re.search(r"(?<![\d.])12(\.0+)?(?![\d.])", a), f"Space A's proportion error (12.0) is not in its row: {a}"
    assert re.search(r"(?<![\d.])0?\.750*(?!\d)", a), f"Space A's outline overlap (0.75) is not in its row: {a}"
    assert re.search(r"(?<![\d.])15(\.0+)?(?![\d.])", a), f"Space A's seconds per picture (15.0) is not in its row: {a}"
    assert re.search(r"(?<![\d.])1\s*(/|of)\s*2(?![\d.])", a), f"Space A's calls that worked (1 of 2) are not in its row: {a}"
    assert re.search(r"(?<![\d.])0\s*(/|of)\s*1(?![\d.])", b), f"Space B's calls that worked (0 of 1) are not in its row: {b}"
    assert not re.search(r"\b(null|undefined|NaN)\b", a + b), f"a missing number is shown raw: {a} | {b}"
    said = words(shown(snap))
    assert "CallBroke" in said and "SpaceDown" in said, f"a failed call does not show its error type:\n{said[:1500]}"
    assert "running" not in said.lower(), f"the page says 'running' when no run is going:\n{said[:1500]}"


def test_the_button_is_in_the_page_under_the_token_field():
    markup = re.sub(r"<script\b.*?</script>", "", BENCH.read_text(), flags=re.S)
    found = re.search(r"""<button\b[^<>]*\bid=["']space-test-run["'][^<>]*>\s*Run the Space test\s*</button>""", markup)
    assert found, 'the bench page has no <button id="space-test-run">Run the Space test</button>'
    assert -1 < markup.find('id="hf-token"') < found.start() < markup.find("Part vendors"), \
        "the button must sit after the Hugging Face token field and before the vendors"


@needs_node
def test_no_token_then_a_saved_token_a_press_a_running_run_and_its_results(tmp_path):
    snaps = run_page(tmp_path, False, NEVER, [
        ["wait"], ["press", "space-test-run"], ["wait"], ["snap", "open"],
        ["type", "hf-token", TOKEN], ["press", "hf-save"], ["wait"], ["snap", "saved"],
        ["press", "space-test-run"], ["wait"], ["snap", "running"],
        ["server", FINISHED], ["wait"], ["snap", "finished"],
        ["press", "hf-remove"], ["wait"], ["snap", "removed"]])
    first, saved, going, done, removed = (snaps[k] for k in ("open", "saved", "running", "finished", "removed"))
    assert first["els"]["space-test-run"]["disabled"], "with no token set the button must be disabled"
    assert "token" in words(shown(first)).lower(), f"nothing says the button is off for want of a token:\n{shown(first)}"
    assert posts(first) == [], "a run was started with no token"
    assert not sheet_shown(first), "a picture is shown although no run was ever made"
    assert "GET /space-test" in first["calls"], "the page never asked GET /space-test when it opened"

    assert not saved["els"]["space-test-run"]["disabled"], "saving a token must enable the button"
    assert "running" not in words(shown(saved)).lower(), "the page says 'running' before anything was started"
    assert len(posts(going)) == 1, f"one press must send one POST /space-test/run, sent {len(posts(going))}"
    assert "running" in words(shown(going)).lower(), f"nothing shows that the run is going:\n{shown(going)}"

    the_results_are_shown(done)
    assert len(posts(done)) == 1
    assert not done["els"]["space-test-run"]["disabled"], "after a run the button must be ready for the next one"
    assert removed["els"]["space-test-run"]["disabled"], "removing the token must disable the button again"

    for name, snap in snaps.items():
        for ident, e in snap["els"].items():
            if (name, ident) != ("open", "hf-token"):
                assert TOKEN not in e["html"] + e["value"] + e["src"], f"the token is on the page, in #{ident}, at '{name}'"
    assert not [c for c in removed["calls"] if TOKEN in c], "the token was put in an address"


@needs_node
def test_an_earlier_run_is_shown_when_the_page_opens(tmp_path):
    snap = run_page(tmp_path, False, FINISHED, [["wait"], ["snap", "open"]])["open"]
    the_results_are_shown(snap)
    assert posts(snap) == [], "opening the page must not start a run"
    assert snap["els"]["space-test-run"]["disabled"], "with no token set the button must be disabled"

    snap = run_page(tmp_path, True, FAILED, [["wait"], ["snap", "open"]])["open"]
    assert "SpaceBroke" in words(shown(snap)), f"a failed run does not show its error type:\n{shown(snap)}"
    assert not snap["els"]["space-test-run"]["disabled"], "a failed run can be tried again"

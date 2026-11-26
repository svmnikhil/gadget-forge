// The live map on the Swarm page. It draws what the server's feed says happened (swarm/events.py): one dotted
// line and one moving dot per interaction. The page's own script (in swarm.html) keeps the cards, the queue and
// the buttons; this file only shows.
(() => {
const W = i => document.getElementById(i);
if (!W('wgrid') || !W('wgrid').getBoundingClientRect) return;
const E = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const T = t => t ? new Date(String(t).replace(' ', 'T') + (/[Z+]/.test(String(t).slice(10)) ? '' : 'Z')).getTime() : 0;
const since = ms => { const s = (Date.now() - ms) / 1000; return s < 90 ? 'just now' : s < 5400 ? Math.round(s / 60) + ' min ago' : s < 129600 ? Math.round(s / 3600) + ' h ago' : Math.round(s / 86400) + ' d ago'; };
const COL = {g: '#2fd16c', a: '#f5a524', r: '#ff4d5a', w: '#f2f2ee'};
const AG = [['conductor', 'C', 'writes specs, reads hard tests'], ['platform', 'P', 'server, queue, checks'], ['viewer', 'V', 'every screen'], ['shell', 'S', 'enclosures'], ['catalogue', 'K', 'parts data']];
const CODE = [['supervisor', 'S', 'Supervisor', 'starts and ends each turn'], ['checks', 'T', 'Checks', 'tests run by code'], ['repo', 'R', 'Repo', 'merges and undoes']];
const GOALS = [['roadmap', 'R', 'Roadmap', 'the plan and its steps'], ['queue', 'Q', 'Work queue', 'what is asked and where it stands']];
const RES = [['catalogue', 'Catalogue'], ['goal_spec_physics', 'Goal and physics'], ['electrical_firmware', 'Electrical'], ['shell', 'Shell'], ['viewer', 'Viewer'], ['platform', 'Platform']];
const CELLS = [['work_items', 'Work items'], ['swarm_turns', 'Turns'], ['epochs', 'Epochs'], ['swarm_counters', 'Counters'], ['graveyard', 'Graveyard'], ['settings', 'Settings'], ['other', 'Everything else']];
const node = (id, l, name, sub) => `<div class="node" id="wn-${id}"><i>${l}</i><div>${E(name)}<span data-rest="${E(sub || '')}">${E(sub || '')}</span></div></div>`;
W('w-agents').innerHTML = AG.map(a => node('a-' + a[0], a[1], a[0], a[2])).join('');
W('w-code').innerHTML = CODE.map(c => node('c-' + c[0], c[1], c[2], c[3])).join('');
W('w-goals').innerHTML = GOALS.map(g => node('g-' + g[0], g[1], g[2], g[3])).join('');
let extra = [];
const drawRes = () => { W('w-res').innerHTML = RES.concat(extra).map(r => node('r-' + r[0], r[1][0].toUpperCase(), r[1], '')).join(''); };
drawRes();
W('w-spine').insertAdjacentHTML('beforeend', CELLS.map(c => `<div class="cell" id="wc-${c[0]}">${c[1]}<span>quiet</span></div>`).join(''));
const dbn = {};

// ---- where things are on the map --------------------------------------------------------------------------
const el = id => id === 'you' ? W('w-you') : W('wn-' + id);
const whoNode = w => !w ? null : AG.some(a => a[0] === w) ? 'a-' + w : CODE.some(c => c[0] === w) ? 'c-' + w : (w === 'you' || w === 'director') ? 'you' : w === 'code' ? 'c-supervisor' : 'a-conductor';
function resNode(element) {
  if (!element) return null;
  if (!RES.concat(extra).some(r => r[0] === element)) { extra.push([element, element.replace(/_/g, ' ')]); drawRes(); }
  return 'r-' + element;
}
function sub(id, text, ms) {
  const n = el(id), s = n && n.querySelector('span'); if (!s) return;
  s.textContent = text; clearTimeout(s._h);
  if (ms) s._h = setTimeout(() => { s.textContent = s.dataset.rest || ''; }, ms);
}
function flash(id, cls, ms) { const n = el(id); if (!n || id === 'you') return; n.classList.add(cls); clearTimeout(n['_' + cls]); n['_' + cls] = setTimeout(() => n.classList.remove(cls), ms || 6000); }

// ---- lines and dots ------------------------------------------------------------------------------------------
const lines = new Map();
function path(a, b) {
  const A = el(a), B = el(b); if (!A || !B) return null;
  const box = W('wgrid').getBoundingClientRect(), ra = A.getBoundingClientRect(), rb = B.getBoundingClientRect();
  const ya = ra.top + Math.min(ra.height / 2, 60) - box.top, yb = rb.top + Math.min(rb.height / 2, 60) - box.top;
  if (Math.abs(ra.left - rb.left) < 8) {           // same column: bow out to the left
    const x = ra.left - box.left, o = 26 + Math.min(40, Math.abs(ya - yb) / 6);
    return `M${x} ${ya} C${x - o} ${ya} ${x - o} ${yb} ${x} ${yb}`;
  }
  const ltr = ra.left < rb.left, x1 = (ltr ? ra.right : ra.left) - box.left, x2 = (ltr ? rb.left : rb.right) - box.left, mx = (x1 + x2) / 2;
  return `M${x1} ${ya} C${mx} ${ya} ${mx} ${yb} ${x2} ${yb}`;
}
function redraw() {
  const now = Date.now(); let h = '';
  for (const [k, l] of lines) {
    const age = now - l.at; if (!l.still && age > 45000) { lines.delete(k); continue; }
    const d = path(l.from, l.to); if (!d) continue;
    h += `<path d="${d}" fill="none" stroke="${COL[l.col]}" stroke-width="${age < 3000 ? 1.6 : 1}" stroke-dasharray="4 5" opacity="${l.still ? .3 : Math.max(.18, 1 - age / 45000)}"/>`;
  }
  W('wlines').innerHTML = h;
}
function link(from, to, col, still) {
  if (!from || !to || from === to || !el(from) || !el(to)) return;
  if (!still) for (const [k, l] of lines) if (l.still) lines.delete(k);     // the first live line clears the faint last turn
  lines.set(from + '>' + to + col, {from, to, col, at: Date.now(), still: !!still});
  redraw();
  if (still) return;
  const d = path(from, to); if (!d) return;
  const ns = 'http://www.w3.org/2000/svg', c = document.createElementNS(ns, 'circle'), m = document.createElementNS(ns, 'animateMotion');
  c.setAttribute('r', '4.5'); c.setAttribute('fill', COL[col]);
  m.setAttribute('dur', '1.1s'); m.setAttribute('path', d); m.setAttribute('begin', 'indefinite'); m.setAttribute('fill', 'freeze');
  c.appendChild(m); W('wpings').appendChild(c);
  try { m.beginElement(); } catch (e) {}
  setTimeout(() => c.remove(), 1250);
}
setInterval(redraw, 1500); window.addEventListener('resize', redraw);

// ---- the ticker ---------------------------------------------------------------------------------------------
const said = [];
function say(text, col, at) {
  const t = new Date(at || Date.now());
  said.unshift(`<p><time>${String(t.getHours()).padStart(2, '0')}:${String(t.getMinutes()).padStart(2, '0')}:${String(t.getSeconds()).padStart(2, '0')}</time><span class="${col || ''}">${E(text)}</span></p>`);
  if (said.length > 60) said.length = 60;
  W('w-tick').innerHTML = said.join('');
}

// ---- one event ------------------------------------------------------------------------------------------------
let items = {}, live = {agent: null}, replaying = false;
const title = id => { const i = items[id]; return i ? String(i.plain || i.title || id).slice(0, 70) : (id || ''); };
function toolTarget(ev) {
  const wr = ev.name === 'Edit' || ev.name === 'Write';
  if (ev.name === 'swarm_brief') return ['g-queue', 'in', 'took its brief'];
  if (ev.name === 'swarm_submit') return ['g-queue', 'out', 'submitted'];
  if (ev.name === 'swarm_run') return ['c-checks', 'out', 'asked for a check'];
  if (ev.path && /^swarm\/plan\//.test(ev.path)) return ['g-roadmap', wr ? 'out' : 'in', (wr ? 'wrote ' : 'read ') + ev.path];
  const r = resNode(ev.to) || (/^(Read|Grep|Glob|Edit|Write)$/.test(ev.name || '') && RES.some(x => x[0] === ev.who) ? 'r-' + ev.who : null);
  return r ? [r, wr ? 'out' : 'in', (wr ? 'wrote ' : ev.name === 'Read' ? 'read ' : 'searched ') + (ev.path || 'a file')] : null;
}
function setAgents() { for (const a of AG) W('wn-a-' + a[0]).classList.toggle('on', live.agent === a[0]); }
function handle(ev) {
  if (ev.item && items[ev.item] && ev.kind === 'moved' && ev.status) { items[ev.item].status = ev.status; focusId = ev.item; }
  if (ev.kind === 'turn_started' && ev.item) focusId = ev.item;
  if (ev.kind === 'check_started') checkNote = 'starting';
  if (ev.kind === 'check') checkNote = ev.tests != null ? `${ev.stage}: ${ev.tests} tests, ${ev.failed || 0} failed` : String(ev.stage || '');
  if (ev.kind === 'verdict') checkNote = ev.verdict === 'pass' ? 'all passed' : `${ev.verdict} at ${ev.stage || 'the harness'}`;
  if (ev.kind !== 'db') setTimeout(renderNow, 0);
  const at = T(ev.at) || Date.now(), who = whoNode(ev.who), res = /^(check_started|check|verdict|moved|decided)$/.test(ev.kind) ? resNode(ev.to) : null;
  switch (ev.kind) {
    case 'db':
      for (const [coll, n] of Object.entries(ev.colls || {})) {
        const id = CELLS.some(c => c[0] === coll) ? coll : 'other', c = W('wc-' + id), t = dbn[id] = dbn[id] || {r: 0, w: 0};
        t.r += n.r || 0; t.w += n.w || 0; c.querySelector('span').textContent = `${t.r} reads · ${t.w} writes`;
        c.classList.add(n.w ? 'lit' : 'rd'); clearTimeout(c._h); c._h = setTimeout(() => c.classList.remove('lit', 'rd'), n.w ? 500 : 900);
      }
      return;
    case 'turn_started':
      live.agent = ev.to; setAgents(); link('c-supervisor', 'a-' + ev.to, 'w'); sub('a-' + ev.to, title(ev.item));
      sub('c-supervisor', `started ${ev.to} on ${String(ev.model || '').replace('claude-', '')}`, 20000);
      return say(`Supervisor started the ${ev.to} agent: ${title(ev.item)}`, '', at);
    case 'turn_ended': {
      const bad = ev.status && ev.status !== 'done';
      link(who, 'c-supervisor', bad ? 'r' : 'w'); if (live.agent === ev.who) live.agent = null; setAgents();
      if (bad) flash(who, 'bad', 60000);
      sub('c-supervisor', `${ev.who} turn ${ev.status}${ev.cost ? ', about $' + Number(ev.cost).toFixed(2) : ''}`, 30000);
      return say(`The ${ev.who} agent's turn ended: ${ev.status}${ev.cost ? ', about $' + Number(ev.cost).toFixed(2) : ''}`, bad ? 'r' : '', at);
    }
    case 'tool': {
      const t = toolTarget(ev); if (!t || !who) return;
      if (t[1] === 'in') { link(t[0], who, 'g'); flash(t[0], 'hit'); } else { link(who, t[0], 'a'); flash(t[0], 'wr'); }
      if (t[0].startsWith('r-') && ev.path) sub(t[0], ev.path, 40000);
      return say(`${ev.who} ${t[2]}`, t[1] === 'in' ? 'g' : 'a', at);
    }
    case 'check_started':
      link('c-checks', res, 'w'); sub('c-checks', 'checking ' + title(ev.item));
      return say(`Checks started on ${title(ev.item)}`, '', at);
    case 'check': {
      const bad = ev.failed > 0, what = ev.unavailable ? `${ev.stage}: cannot run here` : ev.stage === 'scope' ? `scope: ${ev.files ?? 0} files, ${ev.failed || 0} out of bounds` : ev.tests != null ? `${ev.stage}: ${ev.tests} tests, ${ev.failed || 0} failed` : ev.stage;
      link('c-checks', res, bad ? 'r' : 'g'); sub('c-checks', what); if (bad) flash('c-checks', 'bad', 30000);
      return say('Checks, ' + what, bad ? 'r' : 'g', at);
    }
    case 'verdict': {
      const bad = ev.verdict !== 'pass';
      sub('c-checks', bad ? `${ev.verdict} at ${ev.stage || 'the harness'}` : 'passed', 60000); flash('c-checks', bad ? 'bad' : 'hit', 20000);
      return say(`Checks verdict on ${title(ev.item)}: ${ev.verdict}`, bad ? 'r' : 'g', at);
    }
    case 'moved':
      if (ev.status === 'applied') { link('c-repo', res, 'a'); flash(res, 'wr'); sub('c-repo', `merged ${ev.commit || ''}`.trim(), 60000); return say(`Landed: ${title(ev.item)} ${ev.commit ? '(' + ev.commit + ')' : ''}`, 'a', at); }
      if (ev.status === 'reverted') { link('c-repo', res, 'r'); flash('c-repo', 'bad', 60000); sub('c-repo', `undone ${ev.commit || ''}`.trim(), 60000); return say(`Undone: ${title(ev.item)}`, 'r', at); }
      if (ev.status === 'awaiting_director') { link('c-checks', 'you', 'r'); return say(`Your OK is needed: ${title(ev.item)}`, 'r', at); }
      if (ev.status === 'blocked') { if (ev.on === 'director' || ev.on === 'secret') link('g-queue', 'you', 'r'); else link(who, 'g-queue', 'r'); return say(`Stuck${ev.on ? ' on ' + ev.on : ''}: ${title(ev.item)}`, 'r', at); }
      link(who, 'g-queue', 'w'); flash('g-queue', 'hit', 3000);
      return say(`${title(ev.item)}: ${String(ev.was || '').replace(/_/g, ' ')} → ${String(ev.status).replace(/_/g, ' ')}`, '', at);
    case 'asked':
      if (ev.question) { link('g-queue', 'you', 'r'); return say('A question for you joined the queue', 'r', at); }
      if (ev.who === 'director') { link('you', 'g-queue', 'w'); return say('You asked for something', '', at); }
      link('a-conductor', 'g-queue', 'a'); return say(`New work in the queue (from ${ev.who})`, 'a', at);
    case 'decided': link('you', res || 'g-queue', 'w'); return say(`You ${ev.what}: ${title(ev.item)}`, '', at);
    case 'paused': link('c-supervisor', 'you', 'r'); flash('c-supervisor', 'bad', 120000); sub('c-supervisor', 'paused: ' + (ev.why || '')); return say('The swarm paused itself: ' + (ev.why || ''), 'r', at);
    case 'epoch_started': link('c-supervisor', 'g-roadmap', 'a'); return say('An epoch began: the commit is marked and the scorecard measured', 'a', at);
    case 'epoch_ended': link('c-supervisor', 'you', 'r'); return say('The epoch has ended: ' + (ev.why || '') + '. Your decisions are waiting', 'r', at);
    case 'epoch_decided': link('you', 'g-roadmap', 'w'); return say(`You ${ev.what} the epoch`, '', at);
    case 'switched': link('you', 'c-supervisor', 'w'); return say(`You switched the swarm ${ev.on ? 'on' : 'off'}`, '', at);
  }
}

// ---- the strip at the top: what is happening, what stage it is at, what comes next -------------------------------
// One change goes through the same stages every time. The strip shows the stage of the change being worked on (or
// the one that will be next), in words, so the map below never has to be decoded to know what to expect.
const STAGES = [['spec', 'Spec', 'Conductor says what and when it is done'], ['build', 'Test and build', 'the builder writes its test, then the change'],
  ['checks', 'Checks', 'code runs every test'], ['read', 'Read', 'hard work only: the Conductor reads the test'], ['lands', 'Lands', 'merged, with one-click undo']];
const STAGE_OF = {queued: 'spec', designed: 'read', examined: 'build', preflight: 'build', building: 'build', checking: 'checks', awaiting_director: 'ok', applied: 'lands', observed: 'lands', done: 'lands', reverted: 'undone', released: 'closed', blocked: 'stuck'};
const AFTER = {spec: i => `The ${i.element && i.element !== 'conductor' ? i.element : 'right'} agent writes its own test and builds it.`, build: () => 'Code runs every test. That takes about a minute.',
  checks: i => i.complexity === 'hard' ? 'The Conductor reads the test, because this is hard work. Then it lands.' : 'If they pass, it lands by itself.',
  read: () => 'Code checks it once more and it lands.', lands: () => '', ok: () => 'It waits for you.', stuck: () => 'It waits until it is unstuck.', undone: () => '', closed: () => ''};
let focusId = null, checkNote = '';
function renderNow() {
  const d = lastD; if (!d) return;
  const s = d.status || {}, cur = s.current, q = d.queue || {}, dec = d.decisions || [], stuck = d.stuck || [], ep = d.epoch;
  const waiting = (q.waiting || []).slice().reverse(), working = q.working || [];
  const nextUp = waiting.find(i => i.status !== 'queued' || !(i.waitsFor || []).length) || waiting[0];
  const turn = (d.turns || [])[0];
  const it = (cur && turn && items[turn.item]) || working[0] || (focusId && items[focusId]) || nextUp || null;
  focusId = it ? it.id : null;
  const stage = it ? STAGE_OF[it.status] || 'spec' : null, name = it ? String(it.plain || it.title || '').slice(0, 110) : '';
  let say, small = '';
  if (!s.canStart) { say = 'The swarm cannot start.'; small = s.whyNot || ''; }
  else if (ep && ep.ended) { say = 'The epoch has ended. It is waiting for your decisions.'; small = ep.endReason || ''; }
  else if (s.pausedWhy) { say = 'The swarm paused itself.'; small = s.pausedWhy; }
  else if (cur) { say = `The ${cur.agent} agent is ${cur.agent === 'conductor' ? (stage === 'read' ? 'reading a test' : stage === 'ok' ? 'writing up a decision for you' : 'planning the work') : cur.agent === 'code' ? 'merging approved changes' : 'building'}.`; small = name; }
  else if (stage === 'checks' && s.enabled) { say = 'Code is checking a change.'; small = name; }
  else if (!s.enabled) { say = 'The swarm is switched off.'; small = it ? 'Press Start and it carries on with: ' + name : 'Press Start and the Conductor plans the next work.'; }
  else { say = 'Between turns.'; small = s.idleWhy || (nextUp ? 'Next: ' + String(nextUp.plain || nextUp.title).slice(0, 110) : ''); }
  W('w-say').innerHTML = E(say) + (small ? `<small>${E(small)}</small>` : '');
  const order = STAGES.map(x => x[0]), at = order.indexOf(stage), hard = it && it.complexity === 'hard';
  W('w-rail').innerHTML = STAGES.map((x, n) => {
    const skip = x[0] === 'read' && it && !hard, cls = !it ? '' : skip ? 'skip' : stage === 'undone' && x[0] === 'lands' ? 'bad' : at > n || (stage === 'ok' && n < 4) ? 'done' : at === n ? 'now' : '';
    const sub = at === n && x[0] === 'checks' && checkNote ? checkNote : at === n && x[0] === 'lands' ? 'in the code now' : skip ? 'not needed for this one' : x[2];
    return `<div class="st ${cls}"><b>${x[1]}</b><span>${E(sub)}</span></div>`;
  }).join('');
  const then = waiting.filter(i => !it || i.id !== it.id).length;
  W('w-next').textContent = !it ? 'The Conductor plans work from the roadmap.' : (stage === 'lands' || stage === 'undone' || stage === 'closed') ? (nextUp && nextUp.id !== it.id ? String(nextUp.plain || nextUp.title).slice(0, 90) : 'The Conductor plans more work from the roadmap.') : (AFTER[stage] || AFTER.spec)(it) + (then ? ` Then ${then} more in the queue.` : '');
  W('w-youdo').innerHTML = (ep && ep.ended) ? '<a href="#" id="w-openok2">Decide on the epoch</a>' : dec.length ? `<a href="#" id="w-openok2">${dec.length} decision${dec.length === 1 ? '' : 's'} waiting</a>` : stuck.length ? `<a href="#" id="w-openstuck2">${stuck.length} thing${stuck.length === 1 ? ' is' : 's are'} stuck: one click each</a>` : !s.enabled && s.canStart ? 'Press Start when you want it running.' : 'Nothing. It runs by itself.';
  W('w-epochline').innerHTML = ep ? `${E(ep.target)}: ${ep.steps.length ? ep.steps.filter(x => x.state === 'landed').length + ' of ' + ep.steps.length + ' steps, ' : ''}${ep.used.turns} of ${ep.turnBudget} turns used` : 'None open. <a href="#" id="w-openepoch2" style="color:#f5a524">Start one</a> to get a before and after.';
}

// ---- the panels, from the page's own four-second read of /swarm ------------------------------------------------
let lastD = null, okLater = false, seeded = false;
window.onSwarm = d => {
  lastD = d; const s = d.status || {}, turns = d.turns || [], cur = s.current, q = d.queue || {};
  const all = [].concat(q.working || [], q.waiting || [], q.landed || [], q.closed || []); items = Object.fromEntries(all.map(i => [i.id, i]));
  if (!replaying) { live.agent = cur ? cur.agent : null; setAgents(); }
  const cnt = Object.fromEntries((d.counters || []).map(c => [c._id, c])), shown = turns[0];
  for (const a of AG) {
    const sp = W('wn-a-' + a[0]).querySelector('span'), rest = (cnt[a[0]] ? cnt[a[0]].applied + ' landed · ' : '') + a[2]; sp.dataset.rest = rest;
    if (!(cur && cur.agent === a[0])) sp.textContent = rest; else if (shown) sp.textContent = title(shown.item);
  }
  for (const r of RES.concat(extra)) { const n = W('wn-r-' + r[0]), sp = n && n.querySelector('span'); if (!sp) continue; const rest = cnt[r[0]] ? cnt[r[0]].applied + ' landed' : ''; if (sp.textContent === (sp.dataset.rest || '')) sp.textContent = rest; sp.dataset.rest = rest; }
  const landed = (d.counters || []).reduce((n, c) => n + (c.applied || 0), 0), undone = (d.counters || []).reduce((n, c) => n + (c.reverted || 0), 0);
  W('w-hivesub').textContent = `${AG.length} agents · one works at a time`;
  W('w-hivestat').innerHTML = `<span>Landed <b>${landed}</b></span><span class="${undone ? 'hot' : ''}">Undone <b>${undone}</b></span><span>Turns <b>${s.turnsToday ?? 0}/${s.maxTurnsPerDay ?? 0}</b></span>`;
  W('w-hivenow').innerHTML = cur ? `<small>Now</small>${E(cur.agent)} · ${E(shown ? title(shown.item) : '')}` : `<small>Now</small>${!s.canStart ? 'Cannot start' : s.enabled ? 'Between turns' : s.pausedWhy ? 'Paused itself' : 'Switched off'}${shown ? ` · last: ${E(shown.agent)}, ${since(T(shown.startedAt))}` : ''}`;
  const dec = d.decisions || [], stuck = d.stuck || [], b = d.brief || {};
  W('w-youstat').innerHTML = `<span class="${dec.length ? 'hot' : ''}">Decisions <b>${dec.length}</b></span><span class="${stuck.length ? 'hot' : ''}">Stuck <b>${stuck.length}</b></span>`;
  W('w-youlog').innerHTML = (dec.slice(0, 4).map(x => `<p><span class="q">${x.kind === 'question' ? 'Asks' : 'Wants your OK'}:</span> ${E((x.headline || '').slice(0, 80))}</p>`).join('') + (b.youWouldNotice || []).slice(0, 3).map(x => `<p>${E(String(x.text).slice(0, 80))}<em>↳ landed${x.appliedBy === 'you' ? ', you approved' : ''}</em></p>`).join('')) || '<p style="color:#8c8c86">Nothing between you and the swarm yet.</p>';
  W('w-younow').innerHTML = `<small>Now</small>${dec.length ? '<a href="#" id="w-openok">Your OK is needed</a>' : stuck.length ? '<a href="#" id="w-openstuck">Something is stuck</a>' : 'Nothing waits for you'}`;
  const road = (b.roadmap || [])[0];
  const ep = d.epoch, over = !!(ep && ep.ended);
  W('w-goalsub').innerHTML = ep ? `<b>${E(ep.target)}</b> · ${ep.steps.length ? ep.steps.filter(x => x.state === 'landed').length + ' of ' + ep.steps.length + ' target steps · ' : ''}${ep.used.turns}/${ep.turnBudget} turns · about $${Number(ep.used.cost).toFixed(2)} of $${ep.costBudget}${ep.held.length ? ' · ' + ep.held.length + ' held for you' : ''}${over ? ' · <b style="color:#ff4d5a">ended</b>' : ''}`
    : (road ? `<b>${E(road.title)}</b> · ${road.steps.filter(x => x.state === 'landed').length} of ${road.steps.length} steps landed` : 'No roadmap read yet') + ' · <a href="#" id="w-openepoch" style="color:#f5a524">no epoch is open: start one</a>';
  W('epochcard').innerHTML = over ? epochHtml(ep) : '';
  const qs = W('wn-g-queue').querySelector('span'), qrest = `${(q.waiting || []).length} waiting · ${(q.working || []).length} in work · ${(q.landed || []).length} landed`; qs.textContent = qs.dataset.rest = qrest;
  const rs = W('wn-g-roadmap').querySelector('span'), rrest = road ? road.steps.filter(x => x.state === 'in progress').map(x => x.n + '. ' + x.title).slice(0, 2).join(' · ') || 'the plan and its steps' : 'the plan and its steps'; if (rs.textContent === (rs.dataset.rest || '')) rs.textContent = rrest; rs.dataset.rest = rrest;
  const ss = W('wn-c-supervisor').querySelector('span'), srest = !s.canStart ? 'cannot start: ' + (s.whyNot || '') : s.pausedWhy ? 'paused: ' + s.pausedWhy : s.enabled ? 'running' : 'switched off'; if (ss.textContent === (ss.dataset.rest || '')) ss.textContent = srest; ss.dataset.rest = srest;
  W('wn-c-supervisor').classList.toggle('bad', !!s.pausedWhy || !s.canStart);
  const need = dec.length || over;
  W('b-ok').hidden = !need; W('b-ok').textContent = over ? 'The epoch has ended: decide' : `Your OK is needed (${dec.length})`;
  if (!need) okLater = false;
  W('okwrap').hidden = !need || okLater;
  W('w-key').innerHTML = `<b style="color:#2fd16c">Green</b>: reads, and checks that pass. <b style="color:#f5a524">Amber</b>: writes, submissions and merges. <b style="color:#ff4d5a">Red</b>: asks you, fails or is undone. White: code starting and ending turns, and you. Lines fade after 45 seconds.`;
  if (!seeded) {                                   // nothing live yet: show the last turn, faint
    seeded = true;
    if (shown) for (const t of shown.tools || []) { const g = toolTarget({name: t.name, path: t.path, to: t.element, who: shown.agent}); if (g) link(g[1] === 'in' ? g[0] : 'a-' + shown.agent, g[1] === 'in' ? 'a-' + shown.agent : g[0], g[1] === 'in' ? 'g' : 'a', true); }
    if (shown) say(`Last turn: ${shown.agent}, ${since(T(shown.startedAt))}, ${shown.status}`, '', T(shown.startedAt));
  }
  renderNow();
  renderProduct(d);
  redraw();
};
function renderProduct(d) {
  const b = d.brief || {}, sec = (b.roadmap || [])[0], ev = b.landedEver || {};
  if (!sec) { W('w-product').hidden = true; return; }
  const done = sec.steps.filter(x => x.state === 'landed').length;
  W('w-goal').textContent = `${sec.title.replace(/^Epoch \d+:\s*/i, '')}: ${done} of ${sec.steps.length} steps done` + (ev.all ? ` · ${ev.user || 0} of ${ev.all} landed changes are ones a user would notice` : '');
  const mark = {landed: ['✓', 'landed'], 'in progress': ['●', 'progress'], 'waiting on you': ['!', 'you'], 'not started': ['○', 'todo']};
  W('w-steps').innerHTML = sec.steps.map(x => { const m = mark[x.state] || mark['not started']; return `<div class="srow ${m[1]}"><i>${m[0]}</i><span>${E(x.title)}${x.state === 'waiting on you' ? ' (waiting on you)' : x.state === 'in progress' ? ' (in progress)' : ''}</span></div>`; }).join('');
  const left = sec.steps.filter(x => x.state !== 'landed');
  W('w-gap').innerHTML = (sec.goal ? `<div style="margin-bottom:6px">Goal: ${E(sec.goal)}</div>` : '') + (left.length ? '<ul>' + left.slice(0, 4).map(x => `<li>${E(x.title)}</li>`).join('') + (left.length > 4 ? `<li style="color:#8c8c86">and ${left.length - 4} more</li>` : '') + '</ul>' : 'Every step has landed.');
  W('w-cannow').innerHTML = (b.canNow || []).length ? '<ul class="cn">' + b.canNow.slice(0, 5).map(x => `<li>${E(x)}</li>`).join('') + '</ul>' : '<span style="color:#8c8c86">Nothing a user would notice has landed yet.</span>';
}
function epochHtml(ep) {
  const r = ep.recommend || {}, held = ep.heldDecided ? [] : ep.held;
  return `<div class="card"><div class="kind">The epoch has ended · ${E(ep.endReason || '')}</div><h3>${E(ep.target)}</h3>
  <table><tr><th>Measured by code</th><th>At the start</th><th>Now</th><th></th></tr>${ep.rows.map(x => `<tr><td>${E(x.label)}</td><td>${E(x.beforeText)}</td><td>${E(x.afterText)}</td><td class="${x.verdict}">${E(x.verdict)}</td></tr>`).join('')}</table>
  <div class="rec"><b>The numbers suggest: ${r.keep === false ? 'undo' : 'keep'}.</b> ${E(r.because || '')} <span class="none">(${ep.used.turns} turns, about $${Number(ep.used.cost).toFixed(2)}.)</span></div>
  <h4>What landed (${ep.landed.length})</h4>${ep.landed.length ? '<ul>' + ep.landed.slice(0, 10).map(x => `<li>${E(x.text)}</li>`).join('') + (ep.landed.length > 10 ? `<li class="raw">and ${ep.landed.length - 10} more, in the drawer</li>` : '') + '</ul>' : '<p class="none">Nothing landed.</p>'}
  ${held.length ? `<h4>Held for you: ${held.length} change${held.length === 1 ? '' : 's'} to the swarm's own rules</h4><ul>${held.map(x => `<li>${E(x.text)}<span class="none"> · ${E((x.why || []).join('; '))}</span></li>`).join('')}</ul>
  <div class="yn"><div><button class="btn go2" onclick="epochHeld(true)">Yes to all ${held.length}</button>Each is checked again, then merged.</div><div><button class="btn danger" onclick="epochHeld(false)">No to all</button>They go back with your reason.<input id="held-note" placeholder="Why not (needed to say no)"></div></div>` : ''}
  <h4>The epoch itself</h4><div class="yn"><div><button class="btn go2" onclick="epochDecide(true)">Keep the epoch</button>Everything it landed stays. Then you name the next target.</div><div><button class="btn danger" onclick="epochDecide(false)">Undo the epoch</button>Every change it landed is reverted, newest first. Each revert can itself be undone.</div></div></div>`;
}
window.epochDecide = keep => { if (!keep && !confirm('Undo every change this epoch landed? Each is one revert and can itself be undone.')) return; call('POST', '/swarm/epoch/decide', {keep}); };
window.epochHeld = yes => call('POST', '/swarm/epoch/held', {yes, text: (W('held-note') || {}).value || ''});
window.startEpoch = () => {
  const road = (((lastD || {}).brief || {}).roadmap || [])[0], target = prompt('What should this epoch deliver, in a sentence?', road ? road.title : '');
  if (!target) return;
  const turns = Number(prompt('How many turns may it use before it stops and asks you?', '120')) || 120;
  call('POST', '/swarm/epoch', {target, steps: road ? road.steps.filter(x => x.state !== 'landed').map(x => x.n) : [], turns, cost: Math.round(turns * 0.6)});
};
window.openDrawer = focus => { W('drawer').hidden = false; if (focus) setTimeout(() => W('req').focus(), 50); };
W('b-all').onclick = () => { W('drawer').hidden = !W('drawer').hidden; };
W('b-ask').onclick = () => window.openDrawer(true);
W('drawer-x').onclick = () => { W('drawer').hidden = true; };
W('b-ok').onclick = () => { okLater = false; W('okwrap').hidden = false; };
W('ok-hide').onclick = () => { okLater = true; W('okwrap').hidden = true; };
document.addEventListener('click', e => { if (e.target.id === 'w-openok') { e.preventDefault(); W('b-ok').onclick(); } if (e.target.id === 'w-openstuck') { e.preventDefault(); window.openDrawer(); } if (e.target.id === 'w-openepoch' || e.target.id === 'w-openepoch2') { e.preventDefault(); window.startEpoch(); } if (e.target.id === 'w-openok2') { e.preventDefault(); W('b-ok').onclick(); } if (e.target.id === 'w-openstuck2') { e.preventDefault(); window.openDrawer(); } });
document.addEventListener('keydown', e => { if (e.key === 'Escape') { W('drawer').hidden = true; if (!W('okwrap').hidden) W('ok-hide').onclick(); } });

// ---- the connection, and replay ---------------------------------------------------------------------------------
let held = [], stopReplay = false;
function connect() {
  if (!window.EventSource) { W('w-conn').textContent = 'no live feed in this browser'; return; }
  const es = new EventSource('/swarm/events');
  es.onopen = () => { W('w-conn').textContent = 'live'; W('w-conn').className = 'pill alive'; };
  es.onerror = () => { W('w-conn').textContent = 'reconnecting'; W('w-conn').className = 'pill'; };
  es.onmessage = m => { let ev; try { ev = JSON.parse(m.data); } catch (e) { return; } if (replaying && ev.kind !== 'db') held.push(ev); else handle(ev); };
}
W('w-conn').textContent = 'connecting';
connect();
const wait = ms => new Promise(r => setTimeout(r, ms));
W('b-replay').onclick = async () => {
  if (replaying) return;
  const b = (lastD && lastD.brief) || {}, hours = b.since ? Math.min(168, Math.max(1, (Date.now() - T(b.since)) / 3600000)) : 24;
  let evs = [];
  try { evs = (await (await fetch('/swarm/events/history?hours=' + hours.toFixed(2))).json()).events || []; } catch (e) {}
  if (!evs.length) return say('Nothing recorded to replay yet. The feed keeps seven days from when it was switched on.', 'a');
  replaying = true; stopReplay = false; held = []; lines.clear(); W('replaybar').hidden = false;
  for (let i = 0; i < evs.length && !stopReplay; i++) {
    W('replaytext').textContent = `Replaying ${i + 1} of ${evs.length} · ${new Date(T(evs[i].at)).toLocaleString()}`;
    handle(evs[i]);
    const gap = i + 1 < evs.length ? T(evs[i + 1].at) - T(evs[i].at) : 0;
    await wait(Math.max(60, Math.min(450, gap / 60)));
  }
  replaying = false; W('replaybar').hidden = true; say(stopReplay ? 'Replay stopped. Back to live.' : 'Replay finished. Back to live.', 'a');
  held.splice(0).forEach(handle); if (lastD) window.onSwarm(lastD);
};
W('replaystop').onclick = () => { stopReplay = true; };
window.warEvent = handle;
})();

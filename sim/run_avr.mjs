// Run compiled firmware on a simulated ATmega328P and check the behaviour scenarios.
//
//   node run_avr.mjs <hexfile> <behaviour.json> <pins.json>
//
// pins.json: {"btn": "D2" | null, "led": "D9" | null, "sense": {"moisture": "A0"}, "display": true | false}
//
// Button: INPUT_PULLUP with the switch to ground (released = high, pressed = low). A scenario
// {"switch": "on"} is reached with one press from power-up, {"switch": "off"} with two. Every press and
// release edge carries 4 ms of contact bounce (deterministic), so firmware that counts raw edges instead of
// debouncing fails here the way it would on a real tactile switch. A hold test presses for 1.5 s: exactly
// one toggle may result.
// Sensors: a scenario's sense reading (0.0 to 1.0) is put on the ADC channel of the pin that reads it before the
// firmware starts, as the voltage the wiring says that sensor gives: v0 at a reading of 0.0, v1 at 1.0, in a
// straight line between. A sensor whose voltage falls as the reading rises has v0 above v1. With no voltages
// given, the reading is that fraction of 5 V.
// Display: every byte the firmware writes on the I2C bus is recorded and replayed into the display's memory
// the way an SSD1306 or SH1106 controller would store it. Each scenario's screen is saved as a picture when
// pins.screens names a folder. The simulator does not judge what the picture means. It checks that the display
// was written to, that something is lit, and that two scenarios which expect different things on the display
// did not send it the same bytes.
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { deflateSync } from 'node:zlib';
import { writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { CPU, avrInstruction, AVRTimer, timer0Config, timer1Config, timer2Config, AVRIOPort, portBConfig, portCConfig,
         portDConfig, PinState, AVRADC, adcConfig, AVRTWI, twiConfig } from 'avr8js';

const [hexPath, behPath, pinsPath] = process.argv.slice(2);
const MHZ = 16_000_000;
const SETTLE_MS = Number(process.env.GF_SIM_SETTLE_MS || 2500);     // long enough for a start-up screen to pass

function loadHex(path) {
  const flash = new Uint16Array(0x8000);
  const bytes = new Uint8Array(flash.buffer);
  for (const line of readFileSync(path, 'utf8').split('\n')) {
    if (!line.startsWith(':')) continue;
    const len = parseInt(line.substr(1, 2), 16), addr = parseInt(line.substr(3, 4), 16), type = parseInt(line.substr(7, 2), 16);
    if (type !== 0) continue;
    for (let i = 0; i < len; i++) bytes[addr + i] = parseInt(line.substr(9 + i * 2, 2), 16);
  }
  return flash;
}

function pinOf(name) {
  const n = parseInt(name.replace(/^D/i, ''), 10);
  if (Number.isNaN(n)) throw new Error(`cannot map pin ${name}`);
  return n <= 7 ? {port: 'D', bit: n} : {port: 'B', bit: n - 8};
}

function channelOf(name) {
  const m = /^A([0-7])$/i.exec(name);
  if (!m) throw new Error(`${name} is not an analogue pin`);
  return Number(m[1]);
}

const flash = loadHex(hexPath);
const beh = JSON.parse(readFileSync(behPath, 'utf8'));
const pins = JSON.parse(readFileSync(pinsPath, 'utf8'));
const BTN = pins.btn ? pinOf(pins.btn) : null, LED = pins.led ? pinOf(pins.led) : null;
// sense: name -> "A0" (old form) or {pin: "A0", v0: 2.7, v1: 1.3}
// buttons: name -> "D2" (input with pull-up, pressed = low); sound: the output pin driving a buzzer or speaker
const BUTTONS = Object.fromEntries(Object.entries(pins.buttons || {}).map(([k, v]) => [k, pinOf(v)]));
const SOUND = pins.sound ? pinOf(pins.sound) : null;
const SENSE = Object.fromEntries(Object.entries(pins.sense || {}).map(([k, v]) => {
  const o = typeof v === 'string' ? {pin: v} : v;
  return [k, {ch: channelOf(o.pin), v0: o.v0 ?? 0, v1: o.v1 ?? 5}];
}));

// ---- the display's memory, rebuilt from the bytes sent to it -------------------------------------------
const ARGS = {0x81: 1, 0xA8: 1, 0xD3: 1, 0xD5: 1, 0xD9: 1, 0xDA: 1, 0xDB: 1, 0x8D: 1, 0xAD: 1, 0x20: 1, 0x21: 2, 0x22: 2,
              0xA3: 2, 0x26: 6, 0x27: 6, 0x29: 5, 0x2A: 5};
function screenOf(sent) {
  const W = 132, ram = new Uint8Array(W * 8);
  let page = 0, col = 0, mode = 2, c0 = 0, c1 = W - 1, p0 = 0, p1 = 7, maxCol = 0, wrote = false;
  const tx = [];
  for (const b of sent) { if (b >= 0x100) tx.push([]); else if (tx.length) tx[tx.length - 1].push(b); }
  // the controller reads commands as one stream: a command's arguments may come in later transmissions, as they do
  // in sketches that send every command byte on its own
  let pending = null;
  const apply = (c, a) => {
    if (c >= 0xB0 && c <= 0xB7) page = c & 7;
    else if (c <= 0x0F) col = (col & 0xF0) | c;
    else if (c >= 0x10 && c <= 0x1F) col = (col & 0x0F) | ((c & 0x0F) << 4);
    else if (c === 0x20) mode = a[0] & 3;
    else if (c === 0x21) { c0 = a[0]; c1 = a[1]; col = c0; }
    else if (c === 0x22) { p0 = a[0] & 7; p1 = a[1] & 7; page = p0; }
  };
  const command = bytes => {
    for (const b of bytes) {
      if (pending) { pending.a.push(b); if (pending.a.length === pending.n) { apply(pending.c, pending.a); pending = null; } continue; }
      const n = ARGS[b] || 0;
      if (n) pending = {c: b, n, a: []}; else apply(b, []);
    }
  };
  for (const t of tx) {
    if (!t.length) continue;
    const ctl = t[0];
    if (ctl === 0x00) command(t.slice(1));
    else if (ctl === 0x80) { for (let i = 1; i < t.length; i += 2) command([t[i]]); }
    else if (ctl === 0x40) for (const d of t.slice(1)) {
      if (col < W) { ram[page * W + col] = d; wrote = true; if (d) maxCol = Math.max(maxCol, col); }
      col++;
      if (mode === 0 && col > Math.min(c1, W - 1)) { col = c0; page = page >= p1 ? p0 : page + 1; }
    }
  }
  const off = maxCol >= 128 ? 2 : 0;                 // an SH1106 shows columns 2 to 129 of its 132
  const px = new Uint8Array(128 * 64);
  let lit = 0;
  for (let y = 0; y < 64; y++) for (let x = 0; x < 128; x++)
    if (ram[(y >> 3) * W + x + off] & (1 << (y & 7))) { px[y * 128 + x] = 1; lit++; }
  return {px, lit, wrote};
}

function crc32(buf) {
  let c, crc = 0xFFFFFFFF;
  for (let n = 0; n < buf.length; n++) { c = (crc ^ buf[n]) & 0xFF; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; crc = (crc >>> 8) ^ c; }
  return (crc ^ 0xFFFFFFFF) >>> 0;
}
function png(px, scale = 3) {
  const w = 128 * scale, h = 64 * scale, raw = Buffer.alloc((w + 1) * h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++)
    raw[y * (w + 1) + 1 + x] = px[Math.floor(y / scale) * 128 + Math.floor(x / scale)] ? 0xE8 : 0x0C;
  const chunk = (type, data) => {
    const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
    const body = Buffer.concat([Buffer.from(type), data]), crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(body));
    return Buffer.concat([len, body, crc]);
  };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 0;
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]), chunk('IHDR', ihdr),
                        chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}

function boot(sense = {}) {
  const cpu = new CPU(new Uint16Array(flash));
  const ports = {
    B: new AVRIOPort(cpu, portBConfig),
    C: new AVRIOPort(cpu, portCConfig),
    D: new AVRIOPort(cpu, portDConfig),
  };
  new AVRTimer(cpu, timer0Config);              // millis()
  new AVRTimer(cpu, timer1Config);
  new AVRTimer(cpu, timer2Config);
  const adc = new AVRADC(cpu, adcConfig);
  for (const [name, level] of Object.entries(sense)) if (name in SENSE) {
    const t = SENSE[name];
    adc.channelValues[t.ch] = t.v0 + (t.v1 - t.v0) * level;
  }
  const twi = new AVRTWI(cpu, twiConfig, MHZ);
  const sent = [];
  twi.eventHandler = {
    start: () => twi.completeStart(),
    stop: () => twi.completeStop(),
    connectToSlave: (addr, write) => { sent.push(0x100 | addr); twi.completeConnect(true); },
    writeByte: value => { sent.push(value); twi.completeWrite(true); },
    readByte: () => twi.completeRead(0xff),
  };
  const run = ms => { const until = cpu.cycles + ms * (MHZ / 1000); while (cpu.cycles < until) { avrInstruction(cpu); cpu.tick(); } };
  const setBtn = high => { if (BTN) ports[BTN.port].setPin(BTN.bit, high); };
  for (const b of Object.values(BUTTONS)) ports[b.port].setPin(b.bit, true);
  const setNamed = (b, high) => ports[b.port].setPin(b.bit, high);
  const hold = (name, ms) => { const b = BUTTONS[name];
    for (let i = 0; i < 8; i++) { setNamed(b, rnd() > 0.5); run(0.5); } setNamed(b, false); run(ms);
    for (let i = 0; i < 8; i++) { setNamed(b, rnd() > 0.5); run(0.5); } setNamed(b, true); run(60); };
  let soundEdges = 0;
  if (SOUND) { let last = null; ports[SOUND.port].addListener(() => { const now = ports[SOUND.port].pinState(SOUND.bit) === PinState.High;
    if (last !== null && now !== last) soundEdges++; last = now; }); }
  // deterministic contact bounce around each edge
  let seed = 7;
  const rnd = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff;
  const edge = toHigh => { for (let i = 0; i < 8; i++) { setBtn(rnd() > 0.5); run(0.5); } setBtn(toHigh); };
  const press = (holdMs = 90) => { edge(false); run(holdMs); edge(true); run(90); };
  const led = () => LED ? ports[LED.port].pinState(LED.bit) === PinState.High : null;
  setBtn(true); run(120);                       // power-up, pull-up high, let setup() begin
  return {run, press, edge, led, setBtn, sent, hold, sound: () => soundEdges};
}

const out = {scenarios: [], hold_ok: null, ok: true, not_simulated: []};
const shown = [];

for (const sc of beh) {
  const sense = sc.sense || {};
  const unmapped = Object.keys(sense).filter(k => !(k in SENSE));
  const cannot = sc.light != null || sc.knob != null || unmapped.length
    || (sc.switch != null && !BTN) || (sc.expect_led != null && !LED) || (sc.expect_show != null && !pins.display)
    || Object.keys(sc.press || {}).some(k => !(k in BUTTONS)) || (sc.expect_sound != null && !SOUND);
  if (cannot) { out.not_simulated.push(sc.name); continue; }
  const sim = boot(sense);
  if (sc.switch != null) { const presses = sc.switch === 'on' ? 1 : 2; for (let i = 0; i < presses; i++) sim.press(); }
  const presses = Object.entries(sc.press || {});
  if (sc.expect_show != null || Object.keys(sense).length || presses.length) sim.run(SETTLE_MS);
  for (const [name, ms] of presses) sim.hold(name, Math.max(30, Math.min(+ms || 300, 5000)));
  if (presses.length) sim.run(150);
  const row = {name: sc.name, ok: true, problems: []};
  if (sc.expect_sound != null) {
    row.sound_edges = sim.sound();
    const beeped = row.sound_edges > 0;
    if ((sc.expect_sound === 'beep') !== beeped) { row.ok = false; row.problems.push(sc.expect_sound === 'beep' ? 'no sound: the sound pin never changed' : `sound when silence was expected (${row.sound_edges} changes)`); }
  }
  if (sc.expect_led != null) {
    row.expect = sc.expect_led;
    row.got = sim.led() ? 'on' : 'off';
    if (row.got !== row.expect) { row.ok = false; row.problems.push(`light expected ${row.expect}, got ${row.got}`); }
  }
  if (sc.expect_show != null) {
    const data = sim.sent.filter(b => b < 0x100);
    row.show = sc.expect_show;
    row.display_bytes = data.length;
    row.display_hash = createHash('sha1').update(Uint8Array.from(data)).digest('hex').slice(0, 12);
    if (!data.length) { row.ok = false; row.problems.push('nothing was written to the display'); }
    else {
      const scr = screenOf(sim.sent);
      row.lit_pixels = scr.lit;
      if (scr.wrote && !scr.lit) { row.ok = false; row.problems.push('the display was written to but nothing on it is lit'); }
      if (pins.screens && scr.wrote) {
        mkdirSync(pins.screens, {recursive: true});
        row.screen = `${out.scenarios.length + 1}-${sc.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40) || 'scenario'}.png`;
        writeFileSync(join(pins.screens, row.screen), png(scr.px));
      }
    }
    shown.push(row);
  }
  out.scenarios.push(row);
}

for (const a of shown) for (const b of shown) {
  if (a !== b && a.show.trim().toLowerCase() !== b.show.trim().toLowerCase() && a.display_bytes && a.display_hash === b.display_hash) {
    a.ok = false;
    a.problems.push(`the display was sent the same bytes as in '${b.name}', which expects something different`);
  }
}
if (out.scenarios.some(r => !r.ok)) out.ok = false;

if (BTN && LED && beh.some(sc => sc.switch != null && sc.expect_led != null)) {   // hold test: one long press is exactly one toggle
  const sim = boot();
  const before = sim.led();
  sim.edge(false); sim.run(1500);
  const during = sim.led();
  sim.edge(true); sim.run(150);
  const after = sim.led();
  out.hold_ok = during !== before && after === during;
  if (!out.hold_ok) out.ok = false;
}

console.log(JSON.stringify(out));

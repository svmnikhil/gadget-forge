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
// Sensors: a scenario's sense reading (0.0 to 1.0) is put on the ADC channel of the pin that reads it, as
// that fraction of 5 V, before the firmware starts.
// Display: every byte the firmware writes on the I2C bus is recorded. The simulator does not know what the
// bytes draw. It checks that the display was written to, and that two scenarios which expect different
// things on the display did not send it the same bytes.
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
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
const SENSE = Object.fromEntries(Object.entries(pins.sense || {}).map(([k, v]) => [k, channelOf(v)]));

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
  for (const [name, level] of Object.entries(sense)) if (name in SENSE) adc.channelValues[SENSE[name]] = 5 * level;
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
  // deterministic contact bounce around each edge
  let seed = 7;
  const rnd = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff;
  const edge = toHigh => { for (let i = 0; i < 8; i++) { setBtn(rnd() > 0.5); run(0.5); } setBtn(toHigh); };
  const press = (holdMs = 90) => { edge(false); run(holdMs); edge(true); run(90); };
  const led = () => LED ? ports[LED.port].pinState(LED.bit) === PinState.High : null;
  setBtn(true); run(120);                       // power-up, pull-up high, let setup() begin
  return {run, press, edge, led, setBtn, sent};
}

const out = {scenarios: [], hold_ok: null, ok: true, not_simulated: []};
const shown = [];

for (const sc of beh) {
  const sense = sc.sense || {};
  const unmapped = Object.keys(sense).filter(k => !(k in SENSE));
  const cannot = sc.light != null || sc.knob != null || unmapped.length
    || (sc.switch != null && !BTN) || (sc.expect_led != null && !LED) || (sc.expect_show != null && !pins.display);
  if (cannot) { out.not_simulated.push(sc.name); continue; }
  const sim = boot(sense);
  if (sc.switch != null) { const presses = sc.switch === 'on' ? 1 : 2; for (let i = 0; i < presses; i++) sim.press(); }
  if (sc.expect_show != null || Object.keys(sense).length) sim.run(SETTLE_MS);
  const row = {name: sc.name, ok: true, problems: []};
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

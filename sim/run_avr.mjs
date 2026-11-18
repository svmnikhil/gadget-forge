// Run compiled firmware on a simulated ATmega328P and check the behaviour scenarios.
//
//   node run_avr.mjs <hexfile> <behaviour.json> <btnPin> <ledPin>
//
// Button semantics: INPUT_PULLUP with the switch to ground (released = high, pressed = low).
// A scenario {"switch": "on"} is reached with one press from power-up, {"switch": "off"} with two.
// Every press and release edge carries 4 ms of contact bounce (deterministic), so firmware that
// counts raw edges instead of debouncing fails here the way it would on a real tactile switch.
// An extra hold test presses for 1.5 s: exactly one toggle may result (spec F4 class).
import { readFileSync } from 'node:fs';
import { CPU, avrInstruction, AVRTimer, timer0Config, AVRIOPort, portBConfig, portCConfig, portDConfig, PinState } from 'avr8js';

const [hexPath, behPath, btnName, ledName] = process.argv.slice(2);
const MHZ = 16_000_000;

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

const flash = loadHex(hexPath);
const beh = JSON.parse(readFileSync(behPath, 'utf8'));
const BTN = pinOf(btnName), LED = pinOf(ledName);

function boot() {
  const cpu = new CPU(new Uint16Array(flash));
  const ports = {
    B: new AVRIOPort(cpu, portBConfig),
    C: new AVRIOPort(cpu, portCConfig),
    D: new AVRIOPort(cpu, portDConfig),
  };
  new AVRTimer(cpu, timer0Config);              // millis()
  const run = ms => { const until = cpu.cycles + ms * (MHZ / 1000); while (cpu.cycles < until) { avrInstruction(cpu); cpu.tick(); } };
  const setBtn = high => ports[BTN.port].setPin(BTN.bit, high);
  // deterministic contact bounce around each edge
  let seed = 7;
  const rnd = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff;
  const edge = toHigh => { for (let i = 0; i < 8; i++) { setBtn(rnd() > 0.5); run(0.5); } setBtn(toHigh); };
  const press = (holdMs = 90) => { edge(false); run(holdMs); edge(true); run(90); };
  const led = () => ports[LED.port].pinState(LED.bit) === PinState.High;
  setBtn(true); run(120);                       // power-up, pull-up high, let setup() finish
  return {run, press, edge, led, setBtn};
}

const out = {scenarios: [], hold_ok: null, ok: true, not_simulated: []};

for (const sc of beh) {
  if (sc.light != null || sc.knob != null) { out.not_simulated.push(sc.name); continue; }
  const sim = boot();
  const presses = sc.switch === 'on' ? 1 : 2;
  for (let i = 0; i < presses; i++) sim.press();
  const got = sim.led() ? 'on' : 'off';
  const ok = got === sc.expect_led;
  out.scenarios.push({name: sc.name, expect: sc.expect_led, got, ok});
  if (!ok) out.ok = false;
}

{ // hold test: one long press is exactly one toggle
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

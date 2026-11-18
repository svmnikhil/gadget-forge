import { chromium } from '/opt/npm-tools/node_modules/playwright/index.mjs';
const b = await chromium.launch({executablePath:'/usr/bin/google-chrome', args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader','--ignore-gpu-blocklist','--no-sandbox']});
const p = await b.newPage({viewport:{width:1280,height:800}});
p.on('pageerror', e => console.log('pageerror:', String(e).slice(0,300)));
p.on('console', m => { if (m.type()==='error') console.log('console:', m.text().slice(0,200)); });
await p.route('https://unpkg.com/three@0.160.0/**', r => { const f = '/tmp/ui/node_modules/three/' + r.request().url().split('three@0.160.0/')[1]; r.fulfill({path:f, contentType:'application/javascript'}); });
await p.route('https://fonts.googleapis.com/**', r => r.fulfill({body:'', contentType:'text/css'}));
await p.goto('http://127.0.0.1:8765/#/idea/a-desk-light-with-a-push-button'); await p.waitForTimeout(4000);
const m = await p.evaluate(() => ({
  markers: !!document.querySelector('.vizmenu'),
  stepsPos: getComputedStyle(document.querySelector('.steps')).position,
  stageH: document.querySelector('.stage').clientHeight }));
console.log(JSON.stringify(m));
await p.screenshot({path:'final-asm.png'});
await p.evaluate(() => { document.getElementById('vz-wires').click(); });
await p.waitForTimeout(600); await p.screenshot({path:'final-nowires.png'});
await p.goto('http://127.0.0.1:8765/bench.html'); await p.waitForTimeout(2500);
await p.screenshot({path:'final-bench.png'});
await b.close();

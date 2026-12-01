// The finished product in 3D: the printed body, breadboard, dev board, parts and jumper wires, each drawn at its real
// size and place in millimetres (connections.json, as /jobs/<id>/bench returns it, and the body's own files).
// Click a part, a wire or a board pin (or a net chip) to see what it connects to.
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {STLLoader} from 'three/addons/loaders/STLLoader.js';

const P = 2.54, ROWY = {'T+': 0, 'T-': 1, a: 3.5, b: 4.5, c: 5.5, d: 6.5, e: 7.5, f: 10.5, g: 11.5, h: 12.5, i: 13.5, j: 14.5, 'B-': 17, 'B+': 18};
const BB_H = 8.5, MARGIN = 4;
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

export function holeXY(h) {
  const rail = /^[TB][+-]/.test(h) ? h.slice(0, 2) : null, row = rail || h[0], col = +(rail ? h.slice(2) : h.slice(1));
  return [(col - 1) * P, ROWY[row] * P];
}
const mat = (c, o = {}) => new THREE.MeshStandardMaterial({color: c, roughness: .6, metalness: .05, ...o});
const box = (w, h, d, m) => new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m);
const cyl = (r, h, m, seg = 24) => new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg), m);

function labelTexture(lines, w, h, opts = {}) {
  const c = document.createElement('canvas'), k = 8; c.width = w * k; c.height = h * k;
  const g = c.getContext('2d'); g.fillStyle = opts.bg || '#1f4f8f'; g.fillRect(0, 0, c.width, c.height);
  g.fillStyle = opts.fg || '#fff'; g.textAlign = 'center'; g.textBaseline = 'middle';
  for (const [text, x, y, size, rot] of lines) { g.save(); g.translate(x * k, y * k); g.rotate(rot || 0); g.font = `600 ${size * k}px JetBrains Mono, monospace`; g.fillText(text, 0, 0); g.restore(); }
  const t = new THREE.CanvasTexture(c); t.anisotropy = 8; t.colorSpace = THREE.SRGBColorSpace; return t;
}

// The lit area of a display, worked out from the diagonal and pixel count in its name. null when the name gives neither.
export function screenSize(name) {
  const d = /(\d+(?:\.\d+)?)\s*(?:"|''|in\b|inch)/i.exec(name || ''), px = /(\d{2,4})\s*[x×]\s*(\d{2,4})/i.exec(name || '');
  if (!d || !px) return null;
  const w = +px[1], h = +px[2], k = +d[1] * 25.4 / Math.hypot(w, h);
  return [Math.round(w * k * 10) / 10, Math.round(h * k * 10) / 10];
}
const DRAWN = ['led5', 'axial', 'button', 'pot', 'ldr', 'buzzer'];

function partMesh(p, ctx) {
  const s = p.shape3d || {type: 'box'}, g = new THREE.Group(), col = s.colour || '#888';
  const pts = Object.values(p.pins).flat().map(holeXY), cx = pts.reduce((a, q) => a + q[0], 0) / pts.length, cz = pts.reduce((a, q) => a + q[1], 0) / pts.length;
  const leg = mat('#b9bdc1', {metalness: .7, roughness: .3});
  for (const [x, z] of pts) { const l = cyl(.3, 5, leg, 8); l.position.set(x - cx, 2.5, z - cz); g.add(l); }
  const span = Math.max(...pts.map(q => q[0])) - Math.min(...pts.map(q => q[0]));
  if (p.model && !p.on_cable) {
    // the part's own 3D model, already turned and moved so its legs stand in its holes; drawn when it has loaded
    while (g.children.length) g.remove(g.children[0]);
    const lit = s.type === 'led5' ? {transparent: true, opacity: .85, emissive: col, emissiveIntensity: .35} : {};
    const stand = box(Math.max(span, 4), 5, 5, mat(col, {transparent: true, opacity: .25})); stand.position.y = 2.5; g.add(stand);
    new STLLoader().loadAsync(p.model.url).then(geo => {
      geo.rotateX(-Math.PI / 2); geo.computeVertexNormals();
      const m = new THREE.Mesh(geo, mat(col, lit)); m.userData = {kind: 'part', ref: p.ref};
      g.remove(stand); g.add(m); if (ctx.redraw) ctx.redraw();
    }).catch(() => {});
  } else if (s.type === 'led5') {
    const m = mat(col, {transparent: true, opacity: .85, emissive: col, emissiveIntensity: .35});
    const b = cyl(2.5, 6, m); b.position.y = 8; g.add(b);
    const d = new THREE.Mesh(new THREE.SphereGeometry(2.5, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2), m); d.position.y = 11; g.add(d);
    const r = cyl(2.9, 1, m); r.position.y = 5.2; g.add(r);
  } else if (s.type === 'axial') {
    const b = cyl(1.2, Math.max(span - 1.6, 4), mat(col)); b.rotation.z = Math.PI / 2; b.position.y = 4.2; g.add(b);
    for (const dx of [-1.6, -.5, .6]) { const band = cyl(1.26, .5, mat(['#7a4a1e', '#111', '#c0392b'][Math.round(dx + 1.6) % 3])); band.rotation.z = Math.PI / 2; band.position.set(dx, 4.2, 0); g.add(band); }
    const w = cyl(.3, span, leg, 8); w.rotation.z = Math.PI / 2; w.position.y = 4.2; g.add(w);
  } else if (s.type === 'button') {
    const b = box(6, 3.5, 6, mat('#2b2b2b')); b.position.y = 4.2; g.add(b);
    const c = cyl(1.75, 1.6, mat('#111')); c.position.y = 6.6; g.add(c);
  } else if (s.type === 'pot') {
    const b = box(9.5, 5, 9.5, mat(col)); b.position.y = 5.5; g.add(b);
    const k = cyl(3, 1.2, mat('#f2f2f2')); k.position.y = 8.6; g.add(k);
    const n = box(.8, .3, 5, mat('#333')); n.position.y = 9.3; g.add(n);
  } else if (s.type === 'ldr') {
    const d = cyl(2.6, 2, mat(col)); d.rotation.x = Math.PI / 2; d.position.y = 8; g.add(d);
    const f = cyl(2.2, 2.1, mat('#e9d9a6')); f.rotation.x = Math.PI / 2; f.position.y = 8; g.add(f);
  } else if (s.type === 'buzzer') {
    const b = cyl(6, 9.5, mat(col)); b.position.y = 8; g.add(b);
    const hole = cyl(1, .2, mat('#555')); hole.position.y = 12.8; g.add(hole);
  } else if (p.size_mm && !DRAWN.includes(s.type)) {
    // a module, at the size its record gives: the longer side along its row of pins
    const L = Math.max(p.size_mm[0], p.size_mm[1]), Wd = Math.min(p.size_mm[0], p.size_mm[1]), h = p.size_mm[2];
    const plugW = Math.max(span + P, 5);
    if (p.on_cable) {
      // its plug is in the holes; the part itself lies on the desk beside the breadboard, at the end of its cable
      const plug = box(plugW, 6, P, mat('#222')); plug.position.y = 3; g.add(plug);
      const th = h || 1.6, off = (ctx.D - cz) + ctx.mz + 16 + Wd / 2;
      const pcb = box(L, th, Wd, mat(col)); pcb.position.set(0, -BB_H + th / 2, off); g.add(pcb);
      const curve = new THREE.CatmullRomCurve3([new THREE.Vector3(0, 6, 0), new THREE.Vector3(0, 13, off * .3),
        new THREE.Vector3(0, 3, off * .65), new THREE.Vector3(0, -BB_H + th, off - Wd / 2 + 2)]);
      const lead = new THREE.Mesh(new THREE.TubeGeometry(curve, 30, .9, 8), mat('#3a3a3a')); g.add(lead);
      g.away = {meshes: [pcb, lead], L, Wd, th, col};
    } else {
      // the module lies flat on its header where the placement record says: its outline, and its feature from its drawing
      const top = 2.5 + 1.6, [hx, hz] = ctx.margin, local = (x, z) => [x - hx - cx, z - hz - cz];
      const hdr = box(plugW, 2.5, P, mat('#1b1b1b')); hdr.position.y = 1.25; g.add(hdr);
      let ox = 0, oz = (cz < ctx.D / 2 ? -1 : 1) * (Wd / 2 - P / 2), oL = L, oW = Wd;
      if (p.outline_mm) { const a = p.outline_mm.min, b = p.outline_mm.max; [ox, oz] = local((a[0] + b[0]) / 2, (a[1] + b[1]) / 2); oL = b[0] - a[0]; oW = b[1] - a[1]; }
      const pcb = box(oL, 1.6, oW, mat(col)); pcb.position.set(ox, 2.5 + .8, oz); g.add(pcb);
      const ft = (ctx.features || []).find(f => f.ref === p.ref);
      const scr = ft ? ft.size_mm : (p.meets_a_person === 'display' ? screenSize(p.name) : null);
      if (scr && scr[0] <= oL + .5 && scr[1] <= oW + .5) {
        const glass = new THREE.Mesh(new THREE.BoxGeometry(scr[0], .8, scr[1]), new THREE.MeshBasicMaterial({color: '#0c0c0c'}));
        const [fx, fz] = ft ? local(ft.center_mm[0], ft.center_mm[1]) : [ox, oz];
        glass.position.set(fx, top + .4, fz); g.add(glass); g.screen = glass; p.screen_mm = scr; p.screen_known = !!ft;
      }
    }
  } else { const b = box(Math.max(span, 4), 5, 5, mat(col)); b.position.y = 5; g.add(b); }
  g.position.set(cx, BB_H, cz);
  g.traverse(o => { o.userData = {kind: 'part', ref: p.ref}; });
  g.ref = p.ref;
  return g;
}



function addViewCube(el, cam, ctl, onHome) {
  // CAD-style orientation gizmo: dark labelled cube with an RGB axis triad; tracks the camera,
  // hover highlights a face, click snaps the view to it
  const box = document.createElement('div'); box.className = 'viewcube'; el.appendChild(box);
  const ren = new THREE.WebGLRenderer({antialias: true, alpha: true}); ren.setSize(122, 122); box.appendChild(ren.domElement);
  const sc = new THREE.Scene(); const c2 = new THREE.PerspectiveCamera(38, 1, .1, 30);
  sc.add(new THREE.AmbientLight(0xffffff, 1.4));
  const faceTex = (t, bg) => { const cv = document.createElement('canvas'); cv.width = cv.height = 160; const g = cv.getContext('2d');
    g.fillStyle = bg; g.fillRect(0, 0, 160, 160);
    g.strokeStyle = 'rgba(255,255,255,.14)'; g.lineWidth = 6; g.strokeRect(3, 3, 154, 154);
    g.fillStyle = '#e8ebe7'; g.font = '500 30px system-ui'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(t, 80, 84);
    return new THREE.CanvasTexture(cv); };
  const names = ['Right', 'Left', 'Top', 'Bottom', 'Front', 'Back'];       // +x -x +y -y +z -z
  const base = names.map(n => faceTex(n, '#3a423e')), lit = names.map(n => faceTex(n, '#5b6a63'));
  const mats = base.map(t => new THREE.MeshBasicMaterial({map: t}));
  const H = .72;
  const cube = new THREE.Mesh(new THREE.BoxGeometry(H * 2, H * 2, H * 2), mats);
  sc.add(cube);
  sc.add(new THREE.LineSegments(new THREE.EdgesGeometry(cube.geometry),
    new THREE.LineBasicMaterial({color: 0x202623, transparent: true, opacity: .9})));
  // axis triad from the front-bottom-right corner: X red right, Y green toward the viewer, Z blue up
  const axes = [[[1, 0, 0], 0xe5484d, 'X'], [[0, 0, 1], 0x46a758, 'Y'], [[0, 1, 0], 0x3e9ad9, 'Z']];
  const co = new THREE.Vector3(-H, -H, H);
  for (const [d, col, name] of axes) {
    const tip = co.clone().add(new THREE.Vector3(...d).multiplyScalar(2 * H + .34));
    sc.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([co, tip]),
      new THREE.LineBasicMaterial({color: col, linewidth: 2})));
    const cv = document.createElement('canvas'); cv.width = cv.height = 64; const g = cv.getContext('2d');
    g.fillStyle = '#' + col.toString(16).padStart(6, '0'); g.font = '700 38px system-ui';
    g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(name, 32, 36);
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({map: new THREE.CanvasTexture(cv), depthTest: false, transparent: true}));
    sp.scale.setScalar(.36); sp.position.copy(tip).add(new THREE.Vector3(...d).multiplyScalar(.22));
    sc.add(sp);
  }
  const dirs = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
  const ray = new THREE.Raycaster(), ptr = new THREE.Vector2();
  const pick = ev => { const r = ren.domElement.getBoundingClientRect();
    ptr.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ptr, c2);
    const hit = ray.intersectObject(cube)[0];
    return hit && hit.face ? hit.face.materialIndex : -1; };
  let hov = -1;
  ren.domElement.addEventListener('pointermove', ev => { const i = pick(ev);
    if (i !== hov) { if (hov >= 0) mats[hov].map = base[hov]; if (i >= 0) mats[i].map = lit[i]; hov = i;
      ren.domElement.style.cursor = i >= 0 ? 'pointer' : 'default'; } });
  ren.domElement.addEventListener('pointerleave', () => { if (hov >= 0) mats[hov].map = base[hov]; hov = -1; });
  let anim = null;
  const snapTo = d => {
    const dist = cam.position.distanceTo(ctl.target);
    const dir = new THREE.Vector3(...d); if (Math.abs(dir.y) > .99) dir.z = .002; dir.normalize();
    const from = cam.position.clone(), to = ctl.target.clone().addScaledVector(dir, dist), t0 = performance.now();
    anim = () => { const k = Math.min((performance.now() - t0) / 320, 1), e = 1 - Math.pow(1 - k, 3);
      cam.position.lerpVectors(from, to, e); ctl.update(); if (k >= 1) anim = null; };
  };
  ren.domElement.addEventListener('click', ev => { const i = pick(ev); if (i >= 0) snapTo(dirs[i]); });
  ren.domElement.addEventListener('pointerdown', e => e.stopPropagation());
  return () => { if (anim) anim();
    const d = new THREE.Vector3().subVectors(cam.position, ctl.target).normalize();
    c2.position.copy(d).multiplyScalar(4.6); c2.lookAt(0, 0, 0); ren.render(sc, c2); };
}

function addLayerStack(el, items) {
  // vertical stack of layer chips under the view cube; filled chip = visible layer
  const st = document.createElement('div'); st.className = 'layers'; el.appendChild(st);
  for (const it of items) {
    const b = document.createElement('button'); b.className = 'layer on'; b.innerHTML = it.icon + `<span>${it.label}</span>`; b.setAttribute('aria-label', it.label); b.title = it.label;
    b.onclick = () => { const on = !b.classList.contains('on'); b.classList.toggle('on', on); it.set(on); };
    st.appendChild(b);
  }
  return st;
}

const ICONS = {
  eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  cube: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M12 2l9 5v10l-9 5-9-5V7z M12 12l9-5 M12 12v10 M12 12L3 7"/></svg>',
  wire: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 17c4-9 7 4 10-5 1.6-4.4 4-4 6-3"/><circle cx="4" cy="17" r="1.6" fill="currentColor"/><circle cx="20" cy="9" r="1.6" fill="currentColor"/></svg>',
  tag: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 12l-8 8-9-9V4h7l10 8z"/><circle cx="7.5" cy="7.5" r="1.4" fill="currentColor"/></svg>',
  home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/></svg>',
};

function frameScene(cam, ctl, obj, dir, pad = 1.12) {
  // place the camera on `dir` so every corner of the object's box fits the frustum at any aspect
  const bb = new THREE.Box3().setFromObject(obj);
  if (bb.isEmpty()) return;
  const c = bb.getCenter(new THREE.Vector3());
  const d = new THREE.Vector3(...dir).normalize();
  const vt = Math.tan(THREE.MathUtils.degToRad(cam.fov / 2));
  const ht = vt * Math.max(cam.aspect || 1, .3);
  const up = new THREE.Vector3(0, 1, 0), right = new THREE.Vector3().crossVectors(d, up).normalize();
  const upv = new THREE.Vector3().crossVectors(right, d).normalize();
  let need = 1;
  for (const xi of [bb.min.x, bb.max.x]) for (const yi of [bb.min.y, bb.max.y]) for (const zi of [bb.min.z, bb.max.z]) {
    const p = new THREE.Vector3(xi, yi, zi).sub(c);
    const depth = p.dot(d), w = Math.abs(p.dot(right)), h = Math.abs(p.dot(upv));
    need = Math.max(need, depth + w / ht, depth + h / vt);
  }
  cam.position.copy(c).addScaledVector(d, need * pad);
  ctl.target.copy(c); ctl.update();
}

export function mountAssembly(el, data, onSelect) {
  el.innerHTML = '';
  const conn = data.connections, cols = conn.breadboard.columns, W = (cols - 1) * P, D = 18 * P;
  const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(32, 1, 1, 4000);
  const ren = new THREE.WebGLRenderer({antialias: true, alpha: true}); ren.setPixelRatio(Math.min(devicePixelRatio, 2)); el.appendChild(ren.domElement);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a9a96, 1.2));
  const sun = new THREE.DirectionalLight(0xffffff, 1.3); sun.position.set(80, 220, 160); scene.add(sun);
  const root = new THREE.Group(); root.position.set(-W / 2, 0, -D / 2); scene.add(root);

  // breadboard at its real size, holes and rail stripes
  const real = conn.breadboard.size_mm || [], MX = real[0] ? (real[0] - W) / 2 : MARGIN, MZ = real[1] ? (real[1] - D) / 2 : MARGIN;
  const ctx = {D, mz: MZ, margin: conn.breadboard.hole_margin_mm || [MX, MZ], features: conn.features || []};
  const body = box(W + 2 * MX, BB_H, D + 2 * MZ, mat('#f1efe8')); body.position.set(W / 2, BB_H / 2, D / 2); body.userData = {kind: 'breadboard'}; root.add(body);
  const gap = box(W + 2 * MX, .6, 2.2, mat('#d9d6cc')); gap.position.set(W / 2, BB_H - .25, 9 * P); root.add(gap);
  for (const [r, c] of [['T+', '#d22f27'], ['T-', '#2f6fd0'], ['B-', '#2f6fd0'], ['B+', '#d22f27']]) {
    const s = box(W, .1, .35, mat(c)); s.position.set(W / 2, BB_H + .03, (ROWY[r] + (r[1] === '+' ? -.55 : .55)) * P); root.add(s);
  }
  const rows = Object.keys(ROWY), holes = new THREE.InstancedMesh(new THREE.BoxGeometry(1, .2, 1), mat('#3a3a3a'), rows.length * cols), m4 = new THREE.Matrix4();
  let n = 0; for (const r of rows) for (let c = 1; c <= cols; c++) { m4.setPosition((c - 1) * P, BB_H + .02, ROWY[r] * P); holes.setMatrixAt(n++, m4); }
  root.add(holes);

  // dev board
  const bpins = Object.entries(conn.board.pins).flatMap(([name, hs]) => hs.map(h => [name, h]));
  const xs = bpins.map(([, h]) => holeXY(h)[0]), z0 = ROWY[conn.board.rows[0]] * P, z1 = ROWY[conn.board.rows[1]] * P;
  const bl = Math.max(...xs) - Math.min(...xs) + 7.62, bw = z1 - z0 + 2.54, bx = (Math.max(...xs) + Math.min(...xs)) / 2, bz = (z0 + z1) / 2, by = BB_H + 3;
  const lines = bpins.map(([name, h]) => { const [x, z] = holeXY(h); return [name.split('.').pop(), x - bx + bl / 2, z < bz ? 3.4 : bw - 3.4, 1.15, -Math.PI / 2]; });
  lines.push([conn.board.name.split(' (')[0], bl / 2, bw / 2 - 2.6, 1.5, 0]);
  const top = mat('#1f4f8f', {map: labelTexture(lines, bl, bw)});
  const pcb = new THREE.Mesh(new THREE.BoxGeometry(bl, 1.6, bw), [mat('#1f4f8f'), mat('#1f4f8f'), top, mat('#1f4f8f'), mat('#1f4f8f'), mat('#1f4f8f')]);
  pcb.position.set(bx, by, bz); pcb.userData = {kind: 'board'}; root.add(pcb);
  const chip = box(7, 1.2, 7, mat('#161616')); chip.position.set(bx + 4, by + 1.4, bz + 1.2); chip.rotation.y = Math.PI / 4; root.add(chip);
  const usb = box(9, 4, 7.7, mat('#c9ccd1', {metalness: .8, roughness: .25})); usb.position.set(bx - bl / 2 + 3, by + 2.8, bz); root.add(usb);
  const gold = mat('#d6b24a', {metalness: .8, roughness: .3}), pinMeshes = [];
  for (const [name, h] of bpins) {
    const [x, z] = holeXY(h), pm = box(1.1, 4.2, 1.1, gold.clone()); pm.position.set(x, BB_H + 2.1, z);
    pm.userData = {kind: 'pin', pin: name}; root.add(pm); pinMeshes.push(pm);
    const pad = cyl(.75, .15, gold.clone(), 12); pad.position.set(x, by + .85, z); pad.userData = pm.userData; root.add(pad); pinMeshes.push(pad);
  }

  // parts and wires
  const partGroups = conn.parts.map(p => { const g = partMesh(p, ctx); root.add(g); return g; });
  const wireMeshes = conn.wires.map(w => {
    const [ax, az] = holeXY(w.from), [bx2, bz2] = holeXY(w.to), d = Math.hypot(bx2 - ax, bz2 - az), lift = 6 + Math.min(d * .28, 8);
    const curve = new THREE.CatmullRomCurve3([new THREE.Vector3(ax, BB_H - 1, az), new THREE.Vector3(ax, BB_H + lift * .6, az),
      new THREE.Vector3((ax + bx2) / 2, BB_H + lift, (az + bz2) / 2), new THREE.Vector3(bx2, BB_H + lift * .6, bz2), new THREE.Vector3(bx2, BB_H - 1, bz2)]);
    const mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, 40, .62, 10), mat(w.colour, {transparent: true}));
    mesh.userData = {kind: 'wire', net: w.net, id: w.id}; root.add(mesh); return mesh;
  });

  const ctl = new OrbitControls(cam, ren.domElement); ctl.enableDamping = true; ctl.maxPolarAngle = Math.PI / 2.05;
  const HOME = [-.1, .72, .9];
  let touched = false, homeD = 1; ctl.addEventListener('start', () => { touched = true; });
  const frameHome = () => { frameScene(cam, ctl, scene, HOME); homeD = cam.position.distanceTo(ctl.target); };
  const home = () => { touched = false; frameHome(); };
  const fit = () => { const w = el.clientWidth || 600, h = el.clientHeight || 400; ren.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix();
    if (!touched) frameHome(); };
  new ResizeObserver(fit).observe(el); fit();
  ren.domElement.addEventListener('dblclick', home);

  // pin labels: shown for the selected part or net, or for every pin once you zoom in; hidden at the
  // overview distance, where dozens of labels overlap into an unreadable cluster
  const markers = []; let pinsLayer = true, selPins = null;
  for (const p of conn.parts) for (const [pname, holes] of Object.entries(p.pins)) for (const hgroup of [holes]) {
    const [mx, mz] = holeXY(Array.isArray(hgroup) ? hgroup[0] : hgroup);
    const text = `${p.ref}.${pname}`;
    const cnv = document.createElement('canvas'); cnv.width = 128; cnv.height = 40;
    const g2 = cnv.getContext('2d'); g2.font = '600 24px system-ui'; const tw = g2.measureText(text).width + 14;
    g2.fillStyle = 'rgba(22,33,31,.82)'; g2.beginPath(); g2.roundRect((128 - tw) / 2, 2, tw, 32, 8); g2.fill();
    g2.fillStyle = '#fff'; g2.textAlign = 'center'; g2.textBaseline = 'middle'; g2.fillText(text, 64, 19);
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({map: new THREE.CanvasTexture(cnv), depthTest: false, transparent: true}));
    sp.center.set(.5, -.35); sp.position.set(mx, BB_H + 1.2, mz); sp.renderOrder = 5; sp.userData.pin = text;
    root.add(sp); markers.push(sp);
  }

  // orientation cube + vertical layer stack, CAD style
  const hud = document.createElement('div'); hud.className = 'vizhud'; el.appendChild(hud);
  const cubeTick = addViewCube(hud, cam, ctl, home);
  const layersEl = addLayerStack(hud, [
    {label: 'Wires', icon: ICONS.wire, set: on => { for (const w of wireMeshes) w.visible = on; }},
    {label: 'Pins', icon: ICONS.tag, set: on => { pinsLayer = on; }},
  ]);
  const layerChip = (label, icon, set, on = true) => { const b = document.createElement('button'); b.className = 'layer' + (on ? ' on' : ''); b.innerHTML = icon + `<span>${label}</span>`; b.setAttribute('aria-label', label); b.title = label;
    b.onclick = () => { const v = !b.classList.contains('on'); b.classList.toggle('on', v); set(v); }; layersEl.insertBefore(b, layersEl.firstChild); return b; };

  // the printed body, brought into the breadboard's frame from where Archie says the breadboard sits in it. With a
  // body the whole product is turned to stand the way the body was modelled (its +z up).
  const AX = {'+x': [1, 0, 0], '-x': [-1, 0, 0], '+y': [0, 1, 0], '-y': [0, -1, 0], '+z': [0, 0, 1], '-z': [0, 0, -1]};
  const bodyMat = mat('#d9d2c2', {transparent: true, opacity: .34, side: THREE.DoubleSide, depthWrite: false, roughness: .85});
  let bodyGroup = null, bodyMeshes = [], awayMeshes = [];
  const bodyLook = (shown, ghost) => { if (!bodyGroup) return; bodyGroup.visible = shown; bodyMat.opacity = ghost ? .34 : 1; bodyMat.transparent = ghost; bodyMat.depthWrite = !ghost; bodyMat.needsUpdate = true; };
  async function setBody(urls, seat, bays) {
    if (bodyGroup || !seat || !AX[seat.usb_end] || !AX[seat.top_faces]) return false;
    const ex = new THREE.Vector3(...AX[seat.usb_end]).negate(), ey = new THREE.Vector3(...AX[seat.top_faces]), ez = new THREE.Vector3().crossVectors(ex, ey);
    const R = new THREE.Matrix4().makeBasis(ex, ey, ez);                                  // breadboard frame -> body frame
    const cb = seat.min_mm.map((v, i) => (v + seat.max_mm[i]) / 2);
    const toBody = new THREE.Matrix4().makeTranslation(cb[0], cb[1], cb[2]).multiply(R).multiply(new THREE.Matrix4().makeTranslation(-W / 2, -BB_H / 2, -D / 2));
    const fromBody = toBody.clone().invert();
    const geos = await Promise.all(urls.map(u => new STLLoader().loadAsync(u)));
    bodyGroup = new THREE.Group();
    for (const geo of geos) { geo.computeVertexNormals(); const m = new THREE.Mesh(geo, bodyMat); m.applyMatrix4(fromBody); m.userData = {kind: 'body'}; bodyGroup.add(m); bodyMeshes.push(m); }
    root.add(bodyGroup);
    const up = new THREE.Matrix4().makeBasis(new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 0, -1), new THREE.Vector3(0, 1, 0));   // body z -> screen up
    const box3 = new THREE.Box3(); for (const geo of geos) { geo.computeBoundingBox(); box3.union(geo.boundingBox); }
    const c = box3.getCenter(new THREE.Vector3());
    root.position.set(0, 0, 0); root.matrixAutoUpdate = false;
    root.matrix.copy(up).multiply(new THREE.Matrix4().makeTranslation(-c.x, -c.y, -box3.min.z)).multiply(toBody); root.matrixWorldNeedsUpdate = true;
    // a part on a cable lies on the desk in front of the finished product, its cable running from its plug
    root.updateMatrixWorld(true);
    const front = new THREE.Box3().setFromObject(bodyGroup).max.z;
    let slot = 0;
    const bayOf = Object.fromEntries((bays || []).map(b => [b.ref, b]));
    for (const g of partGroups) { if (!g.away) continue;
      for (const m of g.away.meshes) g.remove(m);
      const bay = bayOf[g.ref];
      if (bay) {                                    // it sits in the bay the body gives it, its leads running to their holes
        const sz = bay.max_mm.map((v, i) => v - bay.min_mm[i]), mid = bay.min_mm.map((v, i) => v + sz[i] / 2);
        const pack = new THREE.Mesh(new THREE.BoxGeometry(sz[0], sz[1], sz[2]), mat(g.away.col));
        pack.position.set(mid[0], mid[1], mid[2]); pack.userData = {kind: 'part', ref: g.ref}; bodyGroup.add(pack);
        pack.applyMatrix4(fromBody); bodyGroup.remove(pack); root.add(pack); awayMeshes.push(pack);
        root.updateMatrixWorld(true);
        const plug = g.localToWorld(new THREE.Vector3(0, 6, 0)), end = pack.localToWorld(new THREE.Vector3(0, 0, 0));
        const curve = new THREE.CatmullRomCurve3([plug, plug.clone().lerp(end, .5).add(new THREE.Vector3(0, 8, 0)), end]);
        const lead = new THREE.Mesh(new THREE.TubeGeometry(curve, 30, .9, 8), mat('#3a3a3a'));
        lead.userData = {kind: 'part', ref: g.ref}; scene.add(lead); awayMeshes.push(lead);
        continue;
      }
      const {L, Wd, th, col} = g.away, plug = g.localToWorld(new THREE.Vector3(0, 6, 0)), z = front + 16 + Wd / 2 + slot++ * (Wd + 8);
      const pcb = box(L, th, Wd, mat(col)); pcb.position.set(plug.x, th / 2, z);
      const curve = new THREE.CatmullRomCurve3([plug, new THREE.Vector3(plug.x, Math.max(plug.y * .5, 4), front + 5), new THREE.Vector3(plug.x, 2, front + 10), new THREE.Vector3(plug.x, th, z - Wd / 2 + 2)]);
      const lead = new THREE.Mesh(new THREE.TubeGeometry(curve, 40, .9, 8), mat('#3a3a3a'));
      for (const m of [pcb, lead]) { m.userData = {kind: 'part', ref: g.ref}; scene.add(m); awayMeshes.push(m); } }
    let ghost = true, shown = true;
    layerChip('See inside', ICONS.eye, v => { ghost = v; bodyLook(shown, ghost); });
    layerChip('Body', ICONS.cube, v => { shown = v; bodyLook(shown, ghost); });
    ctl.maxPolarAngle = Math.PI; if (!touched) frameHome();
    return {size_mm: box3.getSize(new THREE.Vector3()).toArray().map(v => Math.round(v * 10) / 10)};
  }
  const tex = new THREE.TextureLoader(), screens = partGroups.map(g => g.screen).filter(Boolean);
  function showScreen(url) { for (const g of screens) { g.material.map = url ? tex.load(url) : null; g.material.color.set(url ? '#ffffff' : '#0c0c0c'); g.material.needsUpdate = true; } }
  const hb = document.createElement('button'); hb.className = 'layer homebtn on'; hb.innerHTML = ICONS.home + '<span>Reset view</span>'; hb.title = 'Put the camera back where it started'; hb.setAttribute('aria-label', 'Reset view');
  hb.onclick = home; hud.querySelector('.layers').appendChild(hb);

  let alive = true; (function loop() { if (!alive) return; requestAnimationFrame(loop); ctl.update();
    const k = .013;                       // constant on-screen size whatever the zoom
    const wp = new THREE.Vector3();
    for (const m of markers) { m.getWorldPosition(wp); const d2 = cam.position.distanceTo(wp); m.scale.set(d2 * k * 3.2, d2 * k, 1);
      m.visible = pinsLayer && (selPins ? selPins.has(m.userData.pin) : d2 < homeD * .55); }
    cubeTick(); ren.render(scene, cam); })();

  // selection
  const netOf = pin => conn.nets.find(nt => nt.pins.includes(pin));
  function select(sel) {
    let nets = [];
    if (sel?.kind === 'net' || sel?.kind === 'wire') nets = conn.nets.filter(nt => nt.name === sel.net);
    else if (sel?.kind === 'pin') nets = [netOf(sel.pin)].filter(Boolean);
    else if (sel?.kind === 'part') nets = conn.nets.filter(nt => nt.pins.some(p => p.startsWith(sel.ref + '.')));
    else if (sel?.kind === 'board') nets = conn.nets.filter(nt => nt.pins.some(p => p.startsWith(conn.board.ref + '.')));
    const names = new Set(nets.map(nt => nt.name)), pinsOn = new Set(nets.flatMap(nt => nt.pins)), any = !!sel;
    selPins = any ? new Set([...pinsOn, ...(sel.kind === 'part' ? markers.map(m => m.userData.pin).filter(p => p.startsWith(sel.ref + '.')) : [])]) : null;
    const quiet = sel?.kind === 'body' || sel?.kind === 'breadboard';
    for (const w of wireMeshes) { const on = !any || quiet || (sel.kind === 'wire' && sel.id != null ? w.userData.id === sel.id : names.has(w.userData.net)); w.material.opacity = on ? 1 : .12; w.scale.setScalar(1); }
    for (const pm of pinMeshes) { const on = any && pinsOn.has(pm.userData.pin); pm.material.emissive.set(on ? '#ffb300' : '#000'); pm.material.emissiveIntensity = on ? .9 : 0; }
    partGroups.forEach((g, i) => { const ref = conn.parts[i].ref, on = !any || quiet || [...pinsOn].some(p => p.startsWith(ref + '.'));
      g.traverse(o => { if (o.material) { o.material.transparent = true; o.material.opacity = on ? (o.material.userData.o ?? (o.material.userData.o = o.material.opacity)) : .18; } }); });
    onSelect(sel, nets);
  }
  const ray = new THREE.Raycaster(), v = new THREE.Vector2(); let down = null;
  ren.domElement.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY]; });
  ren.domElement.addEventListener('pointerup', e => {
    if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return;
    const b = ren.domElement.getBoundingClientRect(); v.set((e.clientX - b.left) / b.width * 2 - 1, -(e.clientY - b.top) / b.height * 2 + 1);
    ray.setFromCamera(v, cam);
    const hits = ray.intersectObjects([...pinMeshes, ...wireMeshes, ...partGroups, ...awayMeshes, pcb, body, ...(bodyGroup && bodyGroup.visible ? bodyMeshes : [])], true).filter(h => h.object.userData.kind);
    const inner = hits.find(h => h.object.userData.kind !== 'body' && h.object.userData.kind !== 'breadboard');   // what is inside wins over the shell around it
    const hit = inner || hits.find(h => h.object.userData.kind === 'body') || hits[0];
    select(hit ? hit.object.userData : null);
  });
  return {select, setBody, showScreen, hasScreen: screens.length > 0, dispose() { alive = false; ren.dispose(); }};
}

// side panel text for a selection
export function describe(sel, nets, data) {
  const conn = data.connections, facts = (data.checks || {}).facts || {}, modes = Object.fromEntries((conn.pinModes || []).map(m => [m.pin, m]));
  const part = Object.fromEntries(conn.parts.map(p => [p.ref, p]));
  const brief = n => { const t = String(n || '').split(/[,(]/)[0].trim(); return t.length > 34 ? t.slice(0, 32) + '…' : t; };
  const pinLabel = p => { const [ref, name] = p.split('.'); if (ref === conn.board.ref) return `<b>${esc(name)}</b> on the board`; const q = part[ref]; return `<b>${esc(ref)}</b> ${esc(name)}${q ? ` · ${esc(brief(q.name))}${q.value ? ' ' + esc(q.value) : ''}` : ''}`; };
  if (!sel) return '';
  let title = '', sub = '', facts2 = [];
  const mm = v => v == null ? '?' : (+v).toFixed(1).replace(/\.0$/, ''), size = sz => sz ? `${mm(sz[0])} × ${mm(sz[1])} × ${mm(sz[2])} mm` : null;
  const row = (k, v) => v ? `<div class="fact"><span>${k}</span><b>${v}</b></div>` : '';
  if (sel.kind === 'part') { const q = part[sel.ref]; title = `${sel.ref} · ${brief(q.name)}${q.value ? ' ' + q.value : ''}`; sub = Object.entries(q.pins).map(([k, hs]) => `${k} ${hs.join(', ')}`).join(' · ');
    if (facts.led_mA && facts.led_mA[sel.ref] != null) sub += ` · up to ${facts.led_mA[sel.ref]} mA`;
    const src = q.source || {};
    facts2 = [row('Size', size(q.size_mm) + (q.size_mm && q.size_mm[2] == null ? ' <i>height not published</i>' : '')),
      row('Screen', q.screen_mm ? `${mm(q.screen_mm[0])} × ${mm(q.screen_mm[1])} mm lit area` + (q.screen_known ? '' : ' <i>size from its name; where it sits on the board is not published, drawn centred</i>') : ''),
      row('Place', q.on_cable ? `on a cable${q.cable ? ` (${esc(q.cable)})` : ''}; plug at x ${mm(q.at_mm[0])}, y ${mm(q.at_mm[1])}` : q.at_mm ? `x ${mm(q.at_mm[0])}, y ${mm(q.at_mm[1])}, z ${mm(q.at_mm[2])} mm` : ''),
      row('Price', src.price != null ? `$${(+src.price).toFixed(2)}${src.vendor ? ' · ' + (src.url ? `<a href="${esc(src.url)}" target="_blank" rel="noopener">${esc(src.vendor)}</a>` : esc(src.vendor)) : ''}` : ''),
      row('Datasheet', src.datasheet ? `<a href="${esc(src.datasheet)}" target="_blank" rel="noopener">open</a>${src.held ? '' : ' · <i>nobody has held this part</i>'}` : '')]; }
  else if (sel.kind === 'body' && data.body) { const b = data.body; title = 'Printed body'; sub = b.pieces.map(p => p.name).join(', ');
    facts2 = [row('Size', size(b.size_mm)), row('Print', b.pieces.map(p => `<a href="${b.files}/${encodeURIComponent(p.file)}">${esc(p.name)}.stl</a>`).join(' · ')),
      row('Design', `<a href="${b.files}/${encodeURIComponent(b.source)}">${esc(b.source)}</a>`),
      ...b.openings.map(o => row(esc(o.for_ref), `${o.size_mm.map(mm).join(' × ')} mm · ${esc(o.why)}`))]; }
  else if (sel.kind === 'breadboard') { title = conn.breadboard.name; facts2 = [row('Size', size(conn.breadboard.size_mm)), row('Origin', 'x, y and z are measured from its corner beside hole column 1')]; }
  else if (sel.kind === 'pin') { const name = sel.pin.split('.')[1], m = modes[name]; title = `Board pin ${name}`; sub = m ? `${m.mode} · ${m.purpose || ''}` : 'power pin';
    if (facts.pin_mA && facts.pin_mA[name] != null) sub += ` · up to ${facts.pin_mA[name]} mA`; }
  else if (sel.kind === 'net' || sel.kind === 'wire') { title = `Net ${sel.net}`; }
  else if (sel.kind === 'board') { title = conn.board.name; sub = 'every connection that starts at the board';
    facts2 = [row('Size', conn.board.size_mm ? `${mm(conn.board.size_mm[0])} × ${mm(conn.board.size_mm[1])} mm` : ''), row('Place', conn.board.at_mm ? `x ${mm(conn.board.at_mm[0])}, y ${mm(conn.board.at_mm[1])}, z ${mm(conn.board.at_mm[2])} mm` : '')]; }
  const list = nets.map(nt => `<div class="cn"><i style="background:${esc(nt.colour)}"></i><div><b>${esc(nt.name)}</b> <span>${esc(nt.purpose || '')}</span><ul>${nt.pins.map(p => `<li>${pinLabel(p)}</li>`).join('')}</ul></div></div>`).join('');
  return `<h3>${esc(title)}</h3>${sub ? `<p>${esc(sub)}</p>` : ''}${facts2.join('')}${list}`;
}

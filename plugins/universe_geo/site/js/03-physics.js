'use strict';

/* ================= SECTION: presets ================= */
function orbitVel(centerMass, r) {
  return Math.sqrt((G * centerMass) / r);
}

function buildSolar() {
  addBody({ name: '太阳', mass: 12000, radius: 10, color: '#ffb347', type: 'star', glow: 0.85,
    position: V3(0, 0, 0), velocity: V3(0, 0, 0) });

  const planets = [
    ['水星', 28, 10, 0.9, '#b8b0a6'],
    ['金星', 42, 20, 1.4, '#e8c98a'],
    ['地球', 58, 28, 1.7, '#4fa8ff'],
    ['火星', 78, 16, 1.3, '#ff7a59'],
    ['木星', 165, 55, 4.4, '#d9a066'],
    ['土星', 220, 35, 3.6, '#e6cfa0'],
    ['天王星', 272, 15, 2.6, '#8ee0e0'],
    ['海王星', 318, 13, 2.5, '#5f7dff']
  ];
  planets.forEach((p, i) => {
    const r = p[1];
    const a = i * 2.1 + 0.4;
    const v = orbitVel(12000, r);
    addBody({
      name: p[0], mass: p[2], radius: p[3], color: p[4],
      position: V3(Math.cos(a) * r, 0, Math.sin(a) * r),
      velocity: V3(-Math.sin(a) * v, 0, Math.cos(a) * v)
    });
  });

  for (let i = 0; i < 30; i++) {
    const a = Math.random() * TAU;
    const r = rand(84, 108);
    const v = orbitVel(12000, r);
    addBody({
      name: '小行星', mass: 0.08, radius: 0.22, color: '#9fb3c8', glow: 0.2,
      position: V3(Math.cos(a) * r, rand(-2.5, 2.5), Math.sin(a) * r),
      velocity: V3(-Math.sin(a) * v, 0, Math.cos(a) * v)
    });
  }

  camera.dist = 780;
  camera.target.set(0, 0, 0);
  camera.yaw = 0.85;
  camera.pitch = 0.52;
}

function buildBinary() {
  const m = 8000, d = 56;
  const v = Math.sqrt((G * m) / (2 * d));
  addBody({ name: '天狼 A', mass: m, radius: 7, color: '#9fd4ff', type: 'star', glow: 0.8,
    position: V3(-d / 2, 0, 0), velocity: V3(0, 0, -v) });
  addBody({ name: '天狼 B', mass: m, radius: 6.4, color: '#ffd08a', type: 'star', glow: 0.8,
    position: V3(d / 2, 0, 0), velocity: V3(0, 0, v) });

  for (let i = 0; i < 10; i++) {
    const r = 168 + i * 18;
    const a = Math.random() * TAU;
    const vv = Math.sqrt((G * 16000) / r);
    addBody({
      name: '行星 ' + (i + 1), mass: rand(15, 70), radius: rand(1.2, 2.6),
      color: ['#4fa8ff', '#7fe0b0', '#ffb066', '#c99bff', '#ff7f9f'][i % 5],
      position: V3(Math.cos(a) * r, rand(-4, 4), Math.sin(a) * r),
      velocity: V3(-Math.sin(a) * vv, 0, Math.cos(a) * vv)
    });
  }
  camera.dist = 560;
  camera.target.set(0, 0, 0);
  camera.yaw = 0.7;
  camera.pitch = 0.42;
}

function buildGalaxy() {
  function cluster(cx, cy, cz, vx, vy, vz, tint, tag) {
    addBody({ name: tag + ' 核心', mass: 5000, radius: 5.5, color: tint[0], type: 'core', glow: 0.9,
      position: V3(cx, cy, cz), velocity: V3(vx, vy, vz) });
    for (let i = 0; i < 55; i++) {
      const r = rand(9, 58);
      const a = Math.random() * TAU;
      const vv = Math.sqrt((G * 5000) / r) * rand(0.85, 1.05);
      addBody({
        name: tag + '·' + (i + 1), mass: 1.0, radius: rand(0.22, 0.45), color: tint[1], glow: 0.25,
        position: V3(cx + Math.cos(a) * r, cy + rand(-4, 4), cz + Math.sin(a) * r),
        velocity: V3(vx - Math.sin(a) * vv, vy + rand(-0.5, 0.5), vz + Math.cos(a) * vv)
      });
    }
  }
  cluster(-230, 0, -90, 5.5, 0, 2.2, ['#ffcf8a', '#8fd0ff'], 'A');
  cluster(230, 0, 90, -5.5, 0, -2.2, ['#ff9ed8', '#c9a8ff'], 'B');
  camera.dist = 950;
  camera.target.set(0, 0, 0);
  camera.yaw = 0.6;
  camera.pitch = 0.66;
}

function buildThree() {
  const m = 5000, r = 78;
  for (let i = 0; i < 3; i++) {
    const a = (i / 3) * TAU + 0.4;
    const v = 7.1;
    addBody({
      name: ['三体 α', '三体 β', '三体 γ'][i], mass: m, radius: 5.2,
      color: ['#ffb45e', '#7fd4ff', '#ff8fa8'][i], type: 'star', glow: 0.8,
      position: V3(Math.cos(a) * r, Math.sin(a * 1.7) * 6, Math.sin(a) * r),
      velocity: V3(-Math.sin(a) * v, rand(-0.8, 0.8), Math.cos(a) * v)
    });
  }
  camera.dist = 420;
  camera.target.set(0, 0, 0);
  camera.yaw = 0.9;
  camera.pitch = 0.38;
}

function buildBlank() {
  camera.dist = 480;
  camera.target.set(0, 0, 0);
  camera.yaw = 0.85;
  camera.pitch = 0.5;
}

function buildBlackHoleMerge() {
  const m = 12000, d = 9;
  const v = Math.sqrt((G * m) / (2 * d));
  addBody({ name: '黑洞 A', mass: m, radius: 2.6, color: '#8a6cff', type: 'bh', glow: 0.2,
    position: V3(-d / 2, 0, 0), velocity: V3(v * 0.5, 0, -v) });
  addBody({ name: '黑洞 B', mass: m, radius: 2.6, color: '#c05cff', type: 'bh', glow: 0.2,
    position: V3(d / 2, 0, 0), velocity: V3(-v * 0.5, 0, v) });
  for (let i = 0; i < 12; i++) {
    const r = 90 + i * 16, a = Math.random() * TAU, vv = orbitVel(m * 2, r);
    addBody({ name: '观测星 ' + (i + 1), mass: rand(4, 18), radius: rand(0.5, 1.1),
      color: ['#9fd4ff', '#ffd3a3', '#c9a8ff'][i % 3], glow: 0.35,
      position: V3(Math.cos(a) * r, rand(-6, 6), Math.sin(a) * r),
      velocity: V3(-Math.sin(a) * vv, 0, Math.cos(a) * vv) });
  }
  camera.dist = 220;
  camera.target.set(0, 0, 0);
  camera.yaw = 0.75;
  camera.pitch = 0.38;
}

function buildTidal() {
  const M = 20000;
  addBody({ name: '超大质量黑洞', mass: M, radius: 4.2, color: '#000000', type: 'bh', glow: 0.15,
    position: V3(0, 0, 0), velocity: V3(0, 0, 0) });
  addBody({ name: '红矮星伴星', mass: 600, radius: 6, color: '#ff6b5a', type: 'reddwarf', glow: 0.78,
    position: V3(125, 0, 0), velocity: V3(0, 0, orbitVel(M, 125) * 0.96) });
  for (let i = 0; i < 4; i++) {
    const r = 52 + i * 14, a = i * 1.7 + 0.3;
    const vv = orbitVel(M, r) * rand(0.25, 0.48);
    addBody({ name: '凝视者 ' + (i + 1), mass: rand(2, 9), radius: rand(0.6, 1.4),
      color: ['#7fd4ff', '#ff9f7a', '#d0a8ff', '#8fe0b0'][i], glow: 0.4,
      position: V3(Math.cos(a) * r, rand(-3, 3), Math.sin(a) * r),
      velocity: V3(-Math.sin(a) * vv, 0, Math.cos(a) * vv) });
  }
  camera.dist = 260;
  camera.target.set(0, 0, 0);
  camera.yaw = 0.8;
  camera.pitch = 0.45;
}

const PRESETS = [
  { key: 'solar', name: '太阳系', desc: '8 行星 + 小行星带', build: buildSolar },
  { key: 'binary', name: '双星系统', desc: '互绕恒星与环双星', build: buildBinary },
  { key: 'bhmerge', name: '黑洞合并', desc: '双黑洞 · 引力波涟漪', build: buildBlackHoleMerge },
  { key: 'tidal', name: '黑洞潮汐', desc: '吸积盘 · 喷流 · 潮汐撕裂', build: buildTidal },
  { key: 'galaxy', name: '星系碰撞', desc: '112 体 · 潮汐撕裂', build: buildGalaxy },
  { key: 'three', name: '三体混沌', desc: '经典不稳定解', build: buildThree },
  { key: 'blank', name: '空宇宙', desc: '从零投放天体', build: buildBlank }
];

function loadPreset(key) {
  const p = PRESETS.find(x => x.key === key) || PRESETS[0];
  world.bodies = [];
  world.particles = [];
  jetParticles.length = 0;
  gwRipples.length = 0;
  pendingFragments.length = 0;
  world.simTime = 0;
  world.collisions = 0;
  world.preset = p.key;
  resetEvolutionRuntime();
  selected = null;
  camera.follow = null;
  p.build();
  computeAccelerations();
  for (const b of world.bodies) {
    b.trailAt = -10;
    b.trail.push(b.position.clone(), b.position.clone());
  }
  if (p.key === 'solar') {
    const earth = world.bodies.find(b => b.name === '地球');
    if (earth) { selected = earth; camera.follow = null; }
  } else if (world.bodies.length) {
    selected = world.bodies[0];
  }
  updatePrediction();
  refreshInspector();
  refreshList();
  document.querySelectorAll('.preset').forEach(el => el.classList.toggle('on', el.dataset.key === p.key));
  toast('已载入场景：' + p.name);
}

/* ================= SECTION: orbit prediction ================= */
let predictPath = [];
let predictTimer = 0;

/* 预测不再冻结世界：把主要天体一起积分，双星/多体下的质心运动会被正确跟随 */
function buildPredictionSystem(exclude, limit) {
  const pool = [];
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    if (!b.alive || b === exclude) continue;
    pool.push(b);
  }
  pool.sort((a, b) => b.mass - a.mass);
  const out = [];
  const n = Math.min(limit, pool.length);
  for (let i = 0; i < n; i++) {
    const b = pool[i];
    out.push({ mass: b.mass, p: b.position.clone(), v: b.velocity.clone(), ax: 0, ay: 0, az: 0 });
  }
  return out;
}

function integratePrediction(sys, steps, dt, trackIdx) {
  const pts = [];
  const n = sys.length;
  for (let s = 0; s < steps; s++) {
    for (let i = 0; i < n; i++) { sys[i].ax = 0; sys[i].ay = 0; sys[i].az = 0; }
    for (let i = 0; i < n; i++) {
      const A = sys[i];
      for (let j = i + 1; j < n; j++) {
        const B = sys[j];
        const dx = B.p.x - A.p.x;
        const dy = B.p.y - A.p.y;
        const dz = B.p.z - A.p.z;
        const d2 = dx * dx + dy * dy + dz * dz + SOFT * SOFT;
        const inv = 1 / Math.sqrt(d2);
        const g = G * inv * inv * inv;
        const mb = g * B.mass;
        A.ax += dx * mb; A.ay += dy * mb; A.az += dz * mb;
        const ma = g * A.mass;
        B.ax -= dx * ma; B.ay -= dy * ma; B.az -= dz * ma;
      }
    }
    for (let i = 0; i < n; i++) {
      const o = sys[i];
      o.v.x += o.ax * dt; o.v.y += o.ay * dt; o.v.z += o.az * dt;
      o.p.x += o.v.x * dt; o.p.y += o.v.y * dt; o.p.z += o.v.z * dt;
    }
    if (trackIdx >= 0) {
      if ((s & 1) === 0) pts.push(sys[trackIdx].p.clone());
      if (sys[trackIdx].p.distanceToSq(camera.target) > 1.6e9) break;
    }
  }
  return pts;
}

function updatePrediction() {
  predictPath = [];
  if (!selected || !selected.alive) return;
  const sys = buildPredictionSystem(selected, 13);
  const me = { mass: selected.mass, p: selected.position.clone(), v: selected.velocity.clone(), ax: 0, ay: 0, az: 0 };
  sys.push(me);
  predictPath = integratePrediction(sys, 300, 0.25, sys.length - 1);
}

/* ================= SECTION: resonance ================= */
/* 找出当前天体真正的引力中心：双星在轨道外围时按“质心 + 总质量”处理 */
function findAttractor(pos, vel, mass, exclude) {
  const pool = [];
  let total = 0;
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    if (!b.alive || b === exclude) continue;
    pool.push(b);
    total += b.mass;
  }
  if (!pool.length) return null;
  pool.sort((a, b) => b.mass - a.mass);
  const A = pool[0];
  const B = pool[1];
  if (B && (A.mass + B.mass) > total * 0.6) {
    const sep = A.position.distanceTo(B.position);
    if (sep > 0.2) {
      const M2 = A.mass + B.mass;
      const cx = (A.position.x * A.mass + B.position.x * B.mass) / M2;
      const cy = (A.position.y * A.mass + B.position.y * B.mass) / M2;
      const cz = (A.position.z * A.mass + B.position.z * B.mass) / M2;
      const cvx = (A.velocity.x * A.mass + B.velocity.x * B.mass) / M2;
      const cvy = (A.velocity.y * A.mass + B.velocity.y * B.mass) / M2;
      const cvz = (A.velocity.z * A.mass + B.velocity.z * B.mass) / M2;
      const r = Math.hypot(pos.x - cx, pos.y - cy, pos.z - cz);
      if (r > sep * 2.5) {
        return { kind: 'pair', cx: cx, cy: cy, cz: cz, vx: cvx, vy: cvy, vz: cvz, mass: M2, sep: sep, pair: [A, B] };
      }
      const near = pos.distanceTo(A.position) <= pos.distanceTo(B.position) ? A : B;
      return { kind: 'body', body: near, mass: near.mass };
    }
  }
  return { kind: 'body', body: A, mass: A.mass };
}

function attractorCenter(at) {
  if (at.kind === 'pair') {
    return { x: at.cx, y: at.cy, z: at.cz, vx: at.vx, vy: at.vy, vz: at.vz, mass: at.mass, body: null };
  }
  const b = at.body;
  return { x: b.position.x, y: b.position.y, z: b.position.z, vx: b.velocity.x, vy: b.velocity.y, vz: b.velocity.z, mass: b.mass, body: b };
}

function inAttractorPair(at, body) {
  return at.kind === 'pair' && (at.pair[0] === body || at.pair[1] === body);
}

function pickResonanceRef(body, at) {
  const c = attractorCenter(at);
  const r0 = Math.hypot(body.position.x - c.x, body.position.y - c.y, body.position.z - c.z);
  let best = null;
  let bd = Infinity;
  for (let i = 0; i < world.bodies.length; i++) {
    const o = world.bodies[i];
    if (!o.alive || o === body || o === c.body || inAttractorPair(at, o) || o.mass < 0.5) continue;
    const r = Math.hypot(o.position.x - c.x, o.position.y - c.y, o.position.z - c.z);
    const d = Math.abs(r - r0);
    if (d < bd) { bd = d; best = o; }
  }
  return best;
}

function orbitalPeriodAround(ref, c) {
  const rx = ref.position.x - c.x;
  const ry = ref.position.y - c.y;
  const rz = ref.position.z - c.z;
  const r = Math.max(Math.hypot(rx, ry, rz), 0.5);
  const vx = ref.velocity.x - c.vx;
  const vy = ref.velocity.y - c.vy;
  const vz = ref.velocity.z - c.vz;
  const vr = (vx * rx + vy * ry + vz * rz) / r;
  const vt = Math.sqrt(Math.max(vx * vx + vy * vy + vz * vz - vr * vr, 0));
  if (vt > 1e-3) return (TAU * r) / vt;
  return TAU * Math.sqrt((r * r * r) / (G * (c.mass + ref.mass)));
}

function bodyPeriodAround(pos, vel, c, mass) {
  const rx = pos.x - c.x;
  const ry = pos.y - c.y;
  const rz = pos.z - c.z;
  const r = Math.max(Math.hypot(rx, ry, rz), 0.5);
  const vx = vel.x - c.vx;
  const vy = vel.y - c.vy;
  const vz = vel.z - c.vz;
  const vr = (vx * rx + vy * ry + vz * rz) / r;
  const vt = Math.sqrt(Math.max(vx * vx + vy * vy + vz * vz - vr * vr, 0));
  if (vt > 1e-3) return (TAU * r) / vt;
  return TAU * Math.sqrt((r * r * r) / (G * (c.mass + mass)));
}

function boundCheck(pos, vel, mass) {
  const at = findAttractor(pos, vel, mass, null);
  if (!at) return true;
  const c = attractorCenter(at);
  const r = Math.max(Math.hypot(pos.x - c.x, pos.y - c.y, pos.z - c.z), 0.3);
  const vx = vel.x - c.vx;
  const vy = vel.y - c.vy;
  const vz = vel.z - c.vz;
  return (0.5 * (vx * vx + vy * vy + vz * vz) - (G * (c.mass + mass)) / r) < 0;
}

/* 一键共振：围绕真实引力中心求半长轴，双星场景按质心处理 */
function applyResonance(body, pNum, qNum, refBody) {
  if (!body || !body.alive) { toast('请先选中一个天体'); return false; }
  const at = findAttractor(body.position, body.velocity, body.mass, body);
  if (!at) { toast('至少需要两个天体才能建立共振轨道'); return false; }
  const c = attractorCenter(at);
  const M = c.mass + body.mass;
  if (body.mass > c.mass * 0.8) { toast('请选择质量明显小于中心天体的对象'); return false; }

  const ratio = clamp(pNum / qNum, 0.15, 8);
  const aMin = (at.kind === 'pair' ? at.sep * 1.35 : c.body.radius * 1.5) + body.radius;
  const aMax = 3500;

  let ref = (refBody && refBody.alive && refBody !== body && refBody !== c.body && !inAttractorPair(at, refBody)) ? refBody : null;
  let a = 0;
  let Tref = 0;

  if (ref) {
    Tref = orbitalPeriodAround(ref, c);
    a = clamp(Math.cbrt((G * M * (Tref * ratio) * (Tref * ratio)) / (TAU * TAU)), aMin, aMax);
  } else {
    /* 自动参考：优先相近轨道，但目标半径不能正好落进别的天体怀里 */
    const cands = [];
    const r0 = Math.hypot(body.position.x - c.x, body.position.y - c.y, body.position.z - c.z);
    for (let i = 0; i < world.bodies.length; i++) {
      const o = world.bodies[i];
      if (!o.alive || o === body || o === c.body || inAttractorPair(at, o) || o.mass < 0.5) continue;
      const rr = Math.hypot(o.position.x - c.x, o.position.y - c.y, o.position.z - c.z);
      cands.push({ b: o, d: Math.abs(rr - r0) });
    }
    cands.sort((x, y) => x.d - y.d);
    const pool = cands.slice(0, 8);
    if (!pool.length) {
      Tref = bodyPeriodAround(body.position, body.velocity, c, body.mass);
      a = clamp(Math.cbrt((G * M * (Tref * ratio) * (Tref * ratio)) / (TAU * TAU)), aMin, aMax);
    } else {
      const needGap = body.radius * 4 + 2;
      let chosen = null;
      let bestA = 0;
      let bestT = 0;
      for (let i = 0; i < pool.length && !chosen; i++) {
        const cand = pool[i].b;
        const tr = orbitalPeriodAround(cand, c);
        const tt = tr * ratio;
        const aa = clamp(Math.cbrt((G * M * tt * tt) / (TAU * TAU)), aMin, aMax);
        let gap = Infinity;
        for (let j = 0; j < world.bodies.length; j++) {
          const o = world.bodies[j];
          if (!o.alive || o === body || o === c.body || inAttractorPair(at, o)) continue;
          const rr = Math.hypot(o.position.x - c.x, o.position.y - c.y, o.position.z - c.z);
          gap = Math.min(gap, Math.abs(aa - rr));
        }
        if (gap > needGap) { chosen = cand; bestA = aa; bestT = tr; }
      }
      /* 若都不够空旷，取间隙最大的那个 */
      let clearBest = -Infinity;
      let fb = pool[0].b, fa = aMin, ft = 0;
      for (let i = 0; i < pool.length; i++) {
        const cand = pool[i].b;
        const tr = orbitalPeriodAround(cand, c);
        const tt = tr * ratio;
        const aa = clamp(Math.cbrt((G * M * tt * tt) / (TAU * TAU)), aMin, aMax);
        let gap = Infinity;
        for (let j = 0; j < world.bodies.length; j++) {
          const o = world.bodies[j];
          if (!o.alive || o === body || o === c.body || inAttractorPair(at, o)) continue;
          const rr = Math.hypot(o.position.x - c.x, o.position.y - c.y, o.position.z - c.z);
          gap = Math.min(gap, Math.abs(aa - rr));
        }
        if (gap > clearBest) { clearBest = gap; fb = cand; fa = aa; ft = tr; }
      }
      if (!chosen) { chosen = fb; bestA = fa; bestT = ft; }
      ref = chosen;
      a = bestA || fa;
      Tref = bestT || ft;
    }
  }
  const T = Tref * ratio;

  let dir = new Vector3(body.position.x - c.x, body.position.y - c.y, body.position.z - c.z);
  if (dir.lengthSq() < 1e-8) dir.set(1, 0, 0);
  dir.normalize();
  const vRel = new Vector3(body.velocity.x - c.vx, body.velocity.y - c.vy, body.velocity.z - c.vz);
  const h = new Vector3().copy(dir).cross(vRel);
  if (h.lengthSq() < 1e-8) h.set(0, 1, 0);
  h.normalize();

  if (ref) {
    const rx = ref.position.x - c.x;
    const ry = ref.position.y - c.y;
    const rz = ref.position.z - c.z;
    const rRef = Math.max(Math.hypot(rx, ry, rz), 0.001);
    if (Math.abs(a - rRef) / rRef < 0.08) {
      const dirRef = new Vector3(rx, ry, rz).normalize();
      const perp = new Vector3().copy(h).cross(dirRef).normalize();
      dir.set(dirRef.x * 0.5 + perp.x * 0.8660254, dirRef.y * 0.5 + perp.y * 0.8660254, dirRef.z * 0.5 + perp.z * 0.8660254).normalize();
    }
  }

  const tang = new Vector3().copy(h).cross(dir).normalize();
  if (vRel.dot(tang) < 0) tang.mul(-1);
  const vmag = Math.sqrt((G * M) / a);

  body.rigidbody.transform.position.set(c.x + dir.x * a, c.y + dir.y * a, c.z + dir.z * a);
  body.rigidbody.transform.markDirty();
  body.rigidbody.velocity.set(c.vx + tang.x * vmag, c.vy + tang.y * vmag, c.vz + tang.z * vmag);
  body.trail.length = 0;
  body.trailAt = world.simTime;
  body.trailDir = null;
  body.trail.push(body.position.clone());
  body.orbit = null;

  computeAccelerations();
  updatePrediction();
  refreshInspector();
  toast('已进入 ' + pNum + ':' + qNum + ' 共振轨道 · ' + (at.kind === 'pair' ? '绕双星质心' : '绕 ' + c.body.name) +
    ' · 半径 ' + a.toFixed(1) + (ref ? '（参考 ' + ref.name + '）' : ''));
  return true;
}

/* ================= SECTION: orbit rings ================= */
/* 拟合相对引力中心的开普勒轨道，并以“移动的质心”为锚点绘制 */
let orbitTimer = 0;
const _orbitPoint = new Vector3();

function orbitKeyOf(at) {
  if (!at) return '';
  if (at.kind === 'pair') {
    const x = at.pair[0].id, y = at.pair[1].id;
    return 'pair:' + (x < y ? x + '-' + y : y + '-' + x);
  }
  return 'body:' + at.body.id;
}

function orbitElements(body) {
  const at = findAttractor(body.position, body.velocity, body.mass, body);
  if (!at) return null;
  const c = attractorCenter(at);
  if (body.mass > c.mass * 0.8) return null;
  const rx = body.position.x - c.x;
  const ry = body.position.y - c.y;
  const rz = body.position.z - c.z;
  const vx = body.velocity.x - c.vx;
  const vy = body.velocity.y - c.vy;
  const vz = body.velocity.z - c.vz;
  const r = Math.sqrt(rx * rx + ry * ry + rz * rz);
  if (r < 1e-3) return null;
  const mu = G * (c.mass + body.mass);
  const hx = ry * vz - rz * vy;
  const hy = rz * vx - rx * vz;
  const hz = rx * vy - ry * vx;
  const h = Math.sqrt(hx * hx + hy * hy + hz * hz);
  if (h < 1e-6) return null;
  const v2 = vx * vx + vy * vy + vz * vz;
  const energy = 0.5 * v2 - mu / r;
  if (energy >= -1e-7) return null;
  const a = -mu / (2 * energy);
  if (!(a > 0.5) || a > 6000) return null;
  const ex = (vy * hz - vz * hy) / mu - rx / r;
  const ey = (vz * hx - vx * hz) / mu - ry / r;
  const ez = (vx * hy - vy * hx) / mu - rz / r;
  const e = Math.sqrt(ex * ex + ey * ey + ez * ez);
  if (e > 0.95) return null;

  let px, py, pz;
  if (e > 1e-4) { px = ex / e; py = ey / e; pz = ez / e; }
  else { px = rx / r; py = ry / r; pz = rz / r; }
  const wx = hx / h, wy = hy / h, wz = hz / h;
  return {
    key: orbitKeyOf(at), at: at, a: a, e: e,
    px: px, py: py, pz: pz,
    wx: wx, wy: wy, wz: wz,
    qx: wy * pz - wz * py,
    qy: wz * px - wx * pz,
    qz: wx * py - wy * px,
    rPeri: a * (1 - e), rApo: a * (1 + e),
    stamp: world.simTime
  };
}

function orbitConsistent(f, nf) {
  if (!f || !nf || f.key !== nf.key) return false;
  if (Math.abs(nf.a - f.a) / Math.max(f.a, 0.001) > 0.12) return false;
  if (Math.abs(nf.e - f.e) > 0.08) return false;
  const dw = nf.wx * f.wx + nf.wy * f.wy + nf.wz * f.wz;
  if (dw < 0.97) return false;
  /* 近圆轨道没有明确的近拱点方向，别拿它做一致性判断 */
  if (f.e > 0.05 || nf.e > 0.05) {
    const dp = nf.px * f.px + nf.py * f.py + nf.pz * f.pz;
    if (dp < 0.9) return false;
  }
  return true;
}

function blendOrbitFit(f, nf) {
  const k = 0.15;
  f.a = f.a * (1 - k) + nf.a * k;
  f.e = f.e * (1 - k) + nf.e * k;
  f.px = f.px * (1 - k) + nf.px * k;
  f.py = f.py * (1 - k) + nf.py * k;
  f.pz = f.pz * (1 - k) + nf.pz * k;
  f.wx = f.wx * (1 - k) + nf.wx * k;
  f.wy = f.wy * (1 - k) + nf.wy * k;
  f.wz = f.wz * (1 - k) + nf.wz * k;
  let l = Math.sqrt(f.px * f.px + f.py * f.py + f.pz * f.pz) || 1;
  f.px /= l; f.py /= l; f.pz /= l;
  l = Math.sqrt(f.wx * f.wx + f.wy * f.wy + f.wz * f.wz) || 1;
  f.wx /= l; f.wy /= l; f.wz /= l;
  f.qx = f.wy * f.pz - f.wz * f.py;
  f.qy = f.wz * f.px - f.wx * f.pz;
  f.qz = f.wx * f.py - f.wy * f.px;
  l = Math.sqrt(f.qx * f.qx + f.qy * f.qy + f.qz * f.qz) || 1;
  f.qx /= l; f.qy /= l; f.qz /= l;
  f.px = f.qy * f.wz - f.qz * f.wy;
  f.py = f.qz * f.wx - f.qx * f.wz;
  f.pz = f.qx * f.wy - f.qy * f.wx;
  f.rPeri = f.a * (1 - f.e);
  f.rApo = f.a * (1 + f.e);
  f.stamp = world.simTime;
}

function orbitCenterNow(fit) {
  const at = fit.at;
  if (at.kind === 'pair') {
    const A = at.pair[0], B = at.pair[1];
    if (!A.alive || !B.alive) return null;
    const M = A.mass + B.mass;
    return {
      x: (A.position.x * A.mass + B.position.x * B.mass) / M,
      y: (A.position.y * A.mass + B.position.y * B.mass) / M,
      z: (A.position.z * A.mass + B.position.z * B.mass) / M
    };
  }
  const b = at.body;
  if (!b.alive) return null;
  return { x: b.position.x, y: b.position.y, z: b.position.z };
}

function updateOrbitFits() {
  const cands = [];
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    if (b.alive && b.mass >= 1.2) cands.push(b);
  }
  cands.sort((x, y) => y.mass - x.mass);
  const picked = cands.slice(0, 16);
  if (selected && selected.alive && picked.indexOf(selected) < 0) picked.push(selected);

  for (let i = 0; i < picked.length; i++) {
    const b = picked[i];
    const nf = orbitElements(b);
    if (!b.orbit) {
      if (nf) b.orbit = { fit: nf, stable: 0, miss: 0 };
      continue;
    }
    if (!nf) { b.orbit = null; continue; }
    if (orbitConsistent(b.orbit.fit, nf)) {
      b.orbit.stable = Math.min(6, b.orbit.stable + 1);
      b.orbit.miss = 0;
      blendOrbitFit(b.orbit.fit, nf);
    } else {
      b.orbit.miss++;
      if (b.orbit.miss >= 3) b.orbit = { fit: nf, stable: 0, miss: 0 };
    }
  }
}

function drawOrbitRings() {
  if (!flags.rings) return;
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    const o = b.orbit;
    if (!o || o.stable < 2) continue;
    const f = o.fit;
    const c = orbitCenterNow(f);
    if (!c) { b.orbit = null; continue; }

    const dr = Math.hypot(b.position.x - c.x, b.position.y - c.y, b.position.z - c.z);
    if (!isFinite(dr) || dr < f.rPeri * 0.72 || dr > f.rApo * 1.34) {
      b.orbit = null;
      continue;
    }

    const isSel = b === selected;
    ctx.strokeStyle = b.color;
    ctx.globalAlpha = isSel ? 0.55 : 0.2;
    ctx.lineWidth = isSel ? 1.25 : 1;
    ctx.beginPath();
    const seg = 96;
    const bAxis = f.a * Math.sqrt(Math.max(0, 1 - f.e * f.e));
    let prev = false;
    for (let k = 0; k <= seg; k++) {
      const E = (k / seg) * TAU;
      const x = f.a * (Math.cos(E) - f.e);
      const y = bAxis * Math.sin(E);
      _orbitPoint.set(
        c.x + x * f.px + y * f.qx,
        c.y + x * f.py + y * f.qy,
        c.z + x * f.pz + y * f.qz
      );
      camera.project(_orbitPoint, tmpProj);
      if (tmpProj.visible) {
        if (prev) ctx.lineTo(tmpProj.x, tmpProj.y);
        else ctx.moveTo(tmpProj.x, tmpProj.y);
        prev = true;
      } else prev = false;
    }
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
}

/* ================= SECTION: rogue cleanup ================= */
let rogueTimer = 0;

/* 长时间（6 秒）保持未束缚且远离系统质心，判定为流浪天体并移除 */
function cullRogues(dt) {
  if (world.bodies.length <= 2) return;
  rogueTimer += dt;
  if (rogueTimer < 0.5) return;
  const step = rogueTimer;
  rogueTimer = 0;

  let M = 0;
  let bx = 0, by = 0, bz = 0;
  let bvx = 0, bvy = 0, bvz = 0;
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    if (!b.alive) continue;
    M += b.mass;
    bx += b.position.x * b.mass;
    by += b.position.y * b.mass;
    bz += b.position.z * b.mass;
    bvx += b.velocity.x * b.mass;
    bvy += b.velocity.y * b.mass;
    bvz += b.velocity.z * b.mass;
  }
  if (M <= 0) return;
  bx /= M; by /= M; bz /= M;
  bvx /= M; bvy /= M; bvz /= M;

  let removed = 0;
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    if (!b.alive) continue;
    const dx = b.position.x - bx;
    const dy = b.position.y - by;
    const dz = b.position.z - bz;
    const r = Math.max(Math.sqrt(dx * dx + dy * dy + dz * dz), 0.3);
    const vx = b.velocity.x - bvx;
    const vy = b.velocity.y - bvy;
    const vz = b.velocity.z - bvz;
    const escaping = 0.5 * (vx * vx + vy * vy + vz * vz) - (G * M) / r > 0;
    if (escaping && r > 1500) b.rogueFor += step;
    else b.rogueFor = Math.max(0, b.rogueFor - step * 2);

    if (b.rogueFor > 6) {
      b.alive = false;
      removed++;
    }
  }

  if (removed) {
    world.bodies = world.bodies.filter(function (x) { return x.alive; });
    if (selected && !selected.alive) { selected = null; camera.follow = null; }
    if (camera.follow && !camera.follow.alive) camera.follow = null;
    uiDirty = true;
    updatePrediction();
    refreshInspector();
    toast('已移除 ' + removed + ' 个飞出系统的流浪天体');
  }
}

/* ================= SECTION: simulation advance ================= */
const MAX_TRAIL_POINTS = 96;
let waveTimer = 0;
const _gwDamp = new Vector3();

function advance(dtReal) {
  const simDt = dtReal * 6 * speed;
  let steps = Math.ceil(simDt / 0.008);
  const n = world.bodies.length;
  let maxSteps = 48;
  if (n > 70) maxSteps = 10;
  if (n > 130) maxSteps = 6;
  if (n > 180) maxSteps = 4;
  steps = clamp(steps, 1, maxSteps);
  const h = simDt / steps;
  /* 引力波辐射损失：近距双黑洞相对速度缓慢衰减，轨道逐渐旋近（动量守恒） */
  for (let i = 0; i < world.bodies.length; i++) {
    const a = world.bodies[i];
    if (!isBH(a)) continue;
    for (let j = i + 1; j < world.bodies.length; j++) {
      const b = world.bodies[j];
      if (!isBH(b)) continue;
      const d = a.position.distanceTo(b.position);
      if (d > 60 || d < 0.01) continue;
      const damp = clamp(simDt * 0.05 / (1 + d * 0.04), 0, 0.04);
      _gwDamp.copy(b.velocity).sub(a.velocity).mul(damp * 0.5);
      a.velocity.add(_gwDamp);
      b.velocity.sub(_gwDamp);
    }
  }
  for (let s = 0; s < steps; s++) stepPhysics(h);
  /* 每个天体积累自己的固有时：靠近黑洞或高速运动时走得更慢 */
  const dilationFactors = [];
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    const tf = timeFactor(b);
    dilationFactors[i] = tf;
    if (b.alive) b.properTime += simDt * tf;
  }
  /* 演化模块只读取上面已算出的 τ/t，不重复求解相对论 */
  updateCelestialEvolution(simDt, dilationFactors);
  checkTidal();
  updateTidal(dtReal, simDt);
  resolveCollisions();
  sampleTrails();
  updateParticles(dtReal);
  updateJets(dtReal);
  updateGWaves();
  waveTimer += dtReal;
  if (waveTimer > 1.1) {
    waveTimer = 0;
    for (let i = 0; i < world.bodies.length; i++) {
      for (let j = i + 1; j < world.bodies.length; j++) {
        const a = world.bodies[i], b = world.bodies[j];
        if (!isBH(a) || !isBH(b)) continue;
        if (a.position.distanceTo(b.position) < 46) {
          addRipple(a.position.clone().add(b.position).mul(0.5), 0.55);
        }
      }
    }
  }
  cullRogues(dtReal);
  orbitTimer += dtReal;
  if (orbitTimer > 0.5) {
    orbitTimer = 0;
    updateOrbitFits();
  }
  predictTimer += dtReal;
  if (flags.orbits && selected && selected.alive && predictTimer > 0.5) {
    predictTimer = 0;
    updatePrediction();
  }
}


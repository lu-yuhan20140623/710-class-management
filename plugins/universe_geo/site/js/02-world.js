'use strict';

/* ================= SECTION: world & bodies ================= */
const G = 1;
const SOFT = 0.6;
const MAX_BODIES = 220;
/* 相对论标度：G=1 时 c 取 140 模拟单位/秒，使 c 与沙盘引力尺度同量级 */
const C_SIM = 140;
const C2 = C_SIM * C_SIM;
const pendingFragments = [];
const jetParticles = [];
const gwRipples = [];
const world = {
  bodies: [],
  particles: [],
  simTime: 0,
  collisions: 0,
  preset: 'solar',
  evolutionStats: { supernovae: 0, births: 0, remnants: 0 }
};
let selected = null;
let uiDirty = false;
let running = true;
let speed = 1;
const flags = {
  trails: true, orbits: true, labels: true, grid: true, fragments: true, rings: true,
  lens: true, tidal: true, reltime: true, vectors: false, evolution: true
};
let spawnMode = false;
let spawnKind = 'planet';

/* ================= SECTION: relativity helpers ================= */
function isBH(b) { return !!b && (b.type === 'bh' || b.type === 'blackhole'); }
function schwarzschild(mass) { return 2 * G * mass / C2; }
function speedBeta(b) { return clamp(b.velocity.length() / C_SIM, 0, 0.999999); }
function lorentzGamma(beta) { return 1 / Math.sqrt(Math.max(1e-12, 1 - beta * beta)); }
/* 弱场近似：外部引力势 + 视界附近修正，再乘狭义相对论时间膨胀 */
function timeFactor(b) {
  const sr = Math.sqrt(Math.max(1e-6, 1 - speedBeta(b) * speedBeta(b)));
  let potential = 0;
  for (let i = 0; i < world.bodies.length; i++) {
    const o = world.bodies[i];
    if (o === b || !o.alive) continue;
    const d = Math.max(o.position.distanceTo(b.position), o.radius * 0.5, 0.05);
    potential += schwarzschild(o.mass) / d;
  }
  if (isBH(b)) potential += Math.min(0.98, schwarzschild(b.mass) / Math.max(b.radius, 0.05));
  return sr * Math.sqrt(clamp(1 - potential, 0.02, 1));
}
function formatProperTime(sec) {
  sec = Math.max(0, sec || 0);
  const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = Math.floor(sec) % 60;
  return (h < 10 ? '0' : '') + h + ':' + (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s;
}
function showSubtitle(text, type) {
  const wrap = document.getElementById('subtitles');
  if (!wrap) return;
  const div = document.createElement('div');
  div.className = 'subtitle ' + (type || 'info');
  div.textContent = text;
  wrap.appendChild(div);
  while (wrap.children.length > 4) wrap.removeChild(wrap.firstChild);
  setTimeout(() => { div.classList.add('out'); setTimeout(() => div.remove(), 560); }, 3200);
}
function addRipple(p, amp) {
  gwRipples.push({ x: p.x, y: p.y, z: p.z, t: world.simTime, amp: amp || 1 });
  if (gwRipples.length > 24) gwRipples.shift();
}
function makeDisk(b) {
  b.disk = [];
  for (let i = 0; i < 150; i++) {
    const r = b.radius * (1.5 + Math.random() * 4.4);
    b.disk.push({
      a: Math.random() * TAU, r: r,
      h: (Math.random() - 0.5) * b.radius * 0.35,
      s: 0.45 + Math.random() * 1.15
    });
  }
}

/* ================= SECTION: stellar evolution ================= */
/* 物理修正版 v1.0：1 M☉ = 5000 模拟质量单位；质量决定命运，禁止逆演化 */
const M_UNIT = 5000;
const TYPE_LOOK = {
  debris:      { label: '碎片',   color: '#9fb3c8', glow: 0.2 },
  planet:      { label: '巨行星', color: '#5fd6ff', glow: 0.45 },
  moon:        { label: '卫星',   color: '#c8c8c8', glow: 0.3 },
  cloud:       { label: '分子云', color: '#8c79ff', glow: 0.32 },
  protostar:   { label: '原恒星', color: '#ffb267', glow: 0.72 },
  brown_dwarf: { label: '褐矮星', color: '#b07a55', glow: 0.32 },
  reddwarf:    { label: '红矮星', color: '#ff6b5a', glow: 0.78 },
  star:        { label: '主序星', color: '#ffd479', glow: 0.85 },
  redgiant:    { label: '红巨星', color: '#ff7043', glow: 1.0 },
  bluegiant:   { label: '蓝巨星', color: '#a8e0ff', glow: 0.98 },
  redsupergiant:{ label: '红超巨星', color: '#ff5a43', glow: 1.06 },
  whitedwarf:  { label: '白矮星', color: '#eaf4ff', glow: 0.72 },
  neutronstar: { label: '中子星', color: '#cfe8ff', glow: 0.95 },
  bh:          { label: '黑洞',   color: '#000000', glow: 0.15 },
  blackhole:   { label: '黑洞',   color: '#000000', glow: 0.15 },
  core:        { label: '核心',   color: '#c9a8ff', glow: 0.6 },
  belt:        { label: '小行星带', color: '#9a8b78', glow: 0.3 },
  compact:     { label: '致密星', color: '#d0e8ff', glow: 0.7 }
};
/* 唯一的分档表：静态重分类与新演化模块共用，不另建阈值体系 */
const EVOLVE = {
  brownMin: 0.013 * M_UNIT,     // 13 M_J
  brownMax: 0.08 * M_UNIT,      // 80 M_J
  redDwarfMax: 0.5 * M_UNIT,
  mainSeqMax: 8 * M_UNIT,
  massiveMax: 20 * M_UNIT,      // 8—20 M☉ 大质量星，>20 M☉ 直落黑洞残骸
  wdLimit: 1.44 * M_UNIT,       // 钱德拉塞卡极限
  tovLimit: 3 * M_UNIT,         // TOV 极限
  wdDensity: 2e3,
  nsDensity: 5e5,
  bhDensity: 1e8
};
/* 演化阶段 → 现有视觉类型；仍由 evolveBody 统一切换 type */
const STAGE_TYPE = {
  molecular_cloud: 'cloud', dissipated: 'debris',
  brown_dwarf: 'brown_dwarf', protostar: 'protostar',
  subgiant: 'star', red_giant: 'redgiant',
  helium_burning_giant: 'redgiant', asymptotic_giant: 'redgiant',
  red_supergiant: 'redsupergiant', advanced_burning: 'redsupergiant',
  iron_core: 'redsupergiant', core_collapse: 'redsupergiant', supernova: 'redsupergiant',
  white_dwarf: 'whitedwarf', neutron_star: 'neutronstar', black_hole: 'bh',
  protoplanetary_disk: 'cloud', planetesimals: 'debris', protoplanet: 'planet',
  molten_surface: 'planet', crust_formation: 'planet', geologically_active: 'planet',
  cooling: 'planet', dead: 'planet',
  gas_protoplanet: 'planet', gas_giant: 'planet', cooling_gas_giant: 'planet',
  icy_body: 'planet', comet: 'debris', active_comet: 'debris', depleted_comet: 'debris',
  asteroid: 'debris', moon: 'moon'
};
function stageVisualType(b) {
  const stage = b && b.evolution && b.evolution.stage;
  if (!stage) return null;
  if (stage === 'supernova') {
    const remnant = b.evolution.flags && b.evolution.flags.remnant;
    return remnant || remnantFor(b);
  }
  if (stage === 'main_sequence') {
    if (b.mass >= EVOLVE.mainSeqMax) return 'bluegiant';
    if (b.mass / M_UNIT < EVOLVE.redDwarfMax) return 'reddwarf';
    return 'star';
  }
  return STAGE_TYPE[stage] || null;
}
function isStarLikeType(t) {
  return t === 'star' || t === 'reddwarf' || t === 'redgiant' ||
    t === 'bluegiant' || t === 'redsupergiant' || t === 'protostar';
}
function isStarLike(b) { return isStarLikeType(b && b.type); }
function remnantFor(b) {
  if (b.mass >= EVOLVE.tovLimit) return 'bh';
  if (b.mass >= EVOLVE.wdLimit) return 'neutronstar';
  return 'whitedwarf';
}
function classifyBody(b, prev) {
  if (isBH(b)) return 'bh';
  const M = b.mass, rho = b.density;
  if (rho >= EVOLVE.bhDensity && M >= EVOLVE.tovLimit) return 'bh';
  if (rho >= EVOLVE.nsDensity) return 'neutronstar';

  /* 演化开启时，阶段决定外观类型；仍然是同一个 evolveBody 入口 */
  if (flags.evolution && b.evolution && b.evolution.stage) {
    const staged = stageVisualType(b);
    if (staged) return staged;
  }

  /* 致密残骸不可逆向演化；越限则按钱德拉塞卡/TOV 极限坍缩 */
  if (prev === 'neutronstar') return M >= EVOLVE.tovLimit ? 'bh' : 'neutronstar';
  if (prev === 'whitedwarf') {
    if (M >= EVOLVE.tovLimit) return 'bh';
    if (M >= EVOLVE.wdLimit) return 'neutronstar';
    return 'whitedwarf';
  }
  /* 静态重分类：红巨星只在越过致密极限时改变，否则保持巨星外观 */
  if (prev === 'redgiant') return M >= EVOLVE.wdLimit ? remnantFor(b) : 'redgiant';

  /* 红矮星只能作为初始低质量恒星存在，不能由主序星降级或合并产生 */
  if (prev === 'reddwarf') {
    return M >= EVOLVE.redDwarfMax ? 'star' : 'reddwarf';
  }
  /* 主序星与蓝巨星也不因质量减少而逆降级 */
  if (prev === 'star') {
    if (M >= EVOLVE.massiveMax) return 'bh';
    if (M >= EVOLVE.mainSeqMax) return 'bluegiant';
    return 'star';
  }
  if (prev === 'bluegiant') {
    if (M >= EVOLVE.massiveMax) return 'bh';
    return 'bluegiant';
  }
  /* 褐矮星：<13 M_J 降为巨行星；>80 M_J 直接升为主序星 */
  if (prev === 'brown_dwarf') {
    if (M >= EVOLVE.brownMax) return 'star';
    if (M < EVOLVE.brownMin) return 'planet';
    return 'brown_dwarf';
  }

  /* 新天体按唯一分档表判定：0.08—0.5 M☉ 为红矮星 */
  if (M >= EVOLVE.massiveMax) return 'bh';
  if (M >= EVOLVE.mainSeqMax) return 'bluegiant';
  if (M >= EVOLVE.redDwarfMax) return 'star';
  if (M >= EVOLVE.brownMax) return 'reddwarf';
  if (M >= EVOLVE.brownMin) return 'brown_dwarf';
  if (M > 0.05) return 'planet';
  return 'debris';
}
function applyTypeAppearance(b, type) {
  const look = TYPE_LOOK[type] || TYPE_LOOK.planet;
  b.type = type;
  b.color = look.color;
  b.glow = look.glow;
  if (isBH(b)) {
    const rs = schwarzschild(b.mass);
    /* 保留视界下界，同时避免继承巨星/行星的巨大半径导致假黑洞 */
    b.radius = clamp(b.radius, rs * 1.05, Math.max(rs * 1.05, rs * 4));
    b.density = b.mass / ((4 / 3) * Math.PI * Math.pow(b.radius, 3));
    makeDisk(b);
  } else if (type === 'whitedwarf' || type === 'neutronstar' || type === 'compact') {
    /* 致密残骸必须按简并密度收缩，否则抛层后会留下巨星半径、致密度反而变小 */
    const rho = type === 'neutronstar' ? EVOLVE.nsDensity : EVOLVE.wdDensity;
    const compactR = clamp(Math.cbrt(b.mass / ((4 / 3) * Math.PI * rho)),
      0.15, Math.max(0.15, b.radius));
    b.radius = compactR;
    b.density = b.mass / ((4 / 3) * Math.PI * Math.pow(compactR, 3));
    if (b.disk) b.disk = null;
  } else if (b.disk) {
    b.disk = null;
  }
}
/* 演化抛射物成对生成：相对母体的总动量为零，避免残骸被回落碎片撞飞 */
function spawnBalancedFragments(b, totalMass, count, color, speed, radius) {
  if (!(totalMass > 0) || !flags.fragments || count <= 0) return 0;
  const n = count % 2 === 0 ? count : count + 1;
  if (world.bodies.length + pendingFragments.length + n > MAX_BODIES - 1) return 0;
  const per = totalMass / n;
  const r = Math.max(radius, 0.5);
  for (let i = 0; i < n; i += 2) {
    const th = Math.random() * TAU;
    const ph = Math.acos(Math.random() * 2 - 1);
    const dir = V3(Math.sin(ph) * Math.cos(th), Math.cos(ph), Math.sin(ph) * Math.sin(th));
    const s = speed * rand(0.85, 1.15);
    pendingFragments.push({
      mass: per, density: 1, color: color, evolutionEjecta: true,
      position: b.position.clone().addScaled(dir, r),
      velocity: b.velocity.clone().addScaled(dir, s)
    });
    pendingFragments.push({
      mass: per, density: 1, color: color, evolutionEjecta: true,
      position: b.position.clone().addScaled(dir, -r),
      velocity: b.velocity.clone().addScaled(dir, -s)
    });
  }
  return n;
}

function supernova(b, remnant) {
  const M = b.mass;
  const eject = Math.max(0, M - Math.max(0.05, M * 0.82));
  const core = M - eject;
  b.setMass(core, false);
  applyTypeAppearance(b, remnant);
  spawnFlash(b.position.x, b.position.y, b.position.z, '#ffb37a', '#ffffff', Math.min(90, 34 + Math.sqrt(M) * 2));
  if (eject > 0.5) {
    const burst = clamp(Math.sqrt((2 * G * core) / Math.max(b.radius, 0.5)) * 1.25, 8, 160);
    spawnBalancedFragments(b, eject, 8, '#ffb37a', burst, Math.max(b.radius * 2 + 0.5, 3));
  }
  addRipple(b.position, 1.8);
  showSubtitle('✦ ' + b.name + ' 超新星爆发 → ' + (TYPE_LOOK[remnant] || TYPE_LOOK.planet).label, 'event');
}
function shedEnvelope(b) {
  const core = Math.min(b.mass * 0.45, EVOLVE.wdLimit * 0.92);
  const lost = b.mass - core;
  b.setMass(core, false);
  spawnFlash(b.position.x, b.position.y, b.position.z, '#ff9a6a', '#ffd479', 34);
  if (core >= EVOLVE.wdLimit) {
    const remnant = remnantFor(b);
    applyTypeAppearance(b, remnant);
    showSubtitle('✦ ' + b.name + ' 核心坍缩 → ' + TYPE_LOOK[remnant].label, 'event');
  } else {
    applyTypeAppearance(b, 'whitedwarf');
    showSubtitle('✦ ' + b.name + ' 抛出外层 → 白矮星', 'info');
  }
  if (lost > 0.5) {
    const burst = clamp(Math.sqrt((2 * G * core) / Math.max(b.radius, 0.3)) * 1.25, 12, 160);
    spawnBalancedFragments(b, lost, 6, '#ff9a6a', burst, Math.max(b.radius * 3, 4));
  }
  toast('演化：' + b.name + ' → ' + (TYPE_LOOK[b.type] || TYPE_LOOK.planet).label);
  uiDirty = true;
  if (selected === b) refreshInspector();
}
function evolveBody(b, quiet) {
  if (!b || !b.alive || b.type === 'debris') return null;
  const prev = b.type;
  const next = classifyBody(b, prev);
  if (next === prev) return null;
  const explosive = (isStarLikeType(prev) || prev === 'whitedwarf' || prev === 'neutronstar') &&
    (next === 'bh' || next === 'neutronstar');
  if (explosive && !quiet) supernova(b, next);
  else applyTypeAppearance(b, next);
  if (!quiet) {
    if (!explosive) {
      showSubtitle('✦ ' + b.name + ' 演化为 ' + (TYPE_LOOK[next] || TYPE_LOOK.planet).label,
        next === 'bh' ? 'event' : 'info');
    }
    toast('演化：' + b.name + ' → ' + (TYPE_LOOK[next] || TYPE_LOOK.planet).label);
    uiDirty = true;
    if (selected === b) refreshInspector();
  }
  return next;
}

class Body {
  constructor(opts) {
    this.id = ++Body._id;
    this.name = opts.name || '天体';
    this.color = opts.color || '#7fd8ff';
    this.type = opts.type || 'planet';
    this.radius = opts.radius || 2;
    this.rigidbody = new Rigidbody(opts.mass, opts.position ? opts.position.clone() : new Vector3());
    if (opts.velocity) this.rigidbody.velocity.copy(opts.velocity);
    this.density = (opts.density != null && opts.density > 0)
      ? opts.density
      : this.rigidbody.mass / ((4 / 3) * Math.PI * Math.pow(Math.max(this.radius, 0.05), 3));
    if (opts.density != null) this.radius = this.radiusFromMass();
    this.trail = [];
    this.trailAt = 0;
    this.trailDir = null;
    this.rogueFor = 0;
    this.alive = true;
    this.evolutionEjecta = !!opts.evolutionEjecta;
    this.glow = opts.glow !== undefined ? opts.glow : 0.5;
    this.flash = 0;
    this.orbit = null;
    this.properTime = opts.properTime || 0;
    this.stellarAge = opts.stellarAge || 0;
    this.temperature = Number.isFinite(Number(opts.temperature))
      ? Number(opts.temperature) : (isStarLike(this) ? 5772 : 120);
    this.luminosity = Number.isFinite(Number(opts.luminosity))
      ? Number(opts.luminosity) : (isStarLike(this) ? 1 : 0.001);
    this.evolution = makeEvolutionState(this, opts);
    this.tearing = 0;
    this.tearTarget = null;
    this.tearMass0 = 0;
    this.disk = null;
    if (isBH(this)) makeDisk(this);
    this._z = 0; this._sx = 0; this._sy = 0; this._r = 0;
  }
  get mass() { return this.rigidbody.mass; }
  get position() { return this.rigidbody.transform.position; }
  get velocity() { return this.rigidbody.velocity; }
  radiusFromMass() {
    return clamp(Math.cbrt(this.rigidbody.mass / ((4 / 3) * Math.PI * this.density)), 0.05, 180);
  }
  setMass(m, evolve) {
    const mm = Math.max(0.001, Number.isFinite(m) ? m : 0.001);
    this.rigidbody.mass = mm;
    this.rigidbody.invMass = 1 / mm;
    this.radius = this.radiusFromMass();
    if (isBH(this)) makeDisk(this);
    if (evolve !== false) evolveBody(this);
  }
  setDensity(d, evolve) {
    this.density = clamp(Number.isFinite(d) ? d : 1, 1e-6, 1e12);
    this.radius = this.radiusFromMass();
    if (evolve !== false) evolveBody(this);
  }
}
Body._id = 0;

function addBody(opts) {
  const b = new Body(opts);
  world.bodies.push(b);
  return b;
}

function computeAccelerations() {
  const bodies = world.bodies;
  const n = bodies.length;
  for (let i = 0; i < n; i++) bodies[i].rigidbody.acceleration.set(0, 0, 0);
  for (let i = 0; i < n; i++) {
    const bi = bodies[i];
    const ai = bi.rigidbody.acceleration;
    const pi = bi.position;
    for (let j = i + 1; j < n; j++) {
      const bj = bodies[j];
      const pj = bj.position;
      const dx = pj.x - pi.x;
      const dy = pj.y - pi.y;
      const dz = pj.z - pi.z;
      const d2 = dx * dx + dy * dy + dz * dz + SOFT * SOFT;
      const invD = 1 / Math.sqrt(d2);
      const s = G * invD * invD * invD;
      const aj = bj.rigidbody.acceleration;
      ai.x += dx * s * bj.mass;
      ai.y += dy * s * bj.mass;
      ai.z += dz * s * bj.mass;
      aj.x -= dx * s * bi.mass;
      aj.y -= dy * s * bi.mass;
      aj.z -= dz * s * bi.mass;
      metrics.gravityPairs++;
    }
  }
  metrics.nbodies += (n * (n - 1)) / 2;
}

function stepPhysics(dt) {
  const bodies = world.bodies;
  const n = bodies.length;
  for (let i = 0; i < n; i++) {
    const rb = bodies[i].rigidbody;
    // 半隐式（leapfrog KDK）第一段：半步加速 + 全程漂移
    rb.velocity.addScaled(rb.acceleration, dt * 0.5);
    rb.transform.position.addScaled(rb.velocity, dt);
    rb.transform.markDirty();
  }
  computeAccelerations();
  for (let i = 0; i < n; i++) {
    const rb = bodies[i].rigidbody;
    rb.velocity.addScaled(rb.acceleration, dt * 0.5);
  }
  world.simTime += dt;
  metrics.integrals += n;
}

/* 碰撞：完全非弹性合并，动量与质量守恒 */
function resolveCollisions() {
  const bodies = world.bodies;
  let merged = false;
  for (let i = 0; i < bodies.length; i++) {
    const a = bodies[i];
    if (!a.alive) continue;
    for (let j = i + 1; j < bodies.length; j++) {
      const b = bodies[j];
      if (!b.alive) continue;
      /* 演化抛射物只作为视觉/质量流，不参与碰撞，避免回落到残骸上造成闪烁和反冲 */
      if (a.evolutionEjecta || b.evolutionEjecta) continue;
      const rr = (a.radius + b.radius) * 0.88;
      if (a.position.distanceToSq(b.position) < rr * rr) {
        mergeBodies(a, b);
        merged = true;
        if (!a.alive) break;
      }
    }
  }
  if (merged) world.bodies = world.bodies.filter(b => b.alive);
  if (pendingFragments.length) {
    for (let i = 0; i < pendingFragments.length; i++) {
      if (world.bodies.length >= MAX_BODIES) break;
      const f = pendingFragments[i];
      const frag = addBody({
        name: '碎片', mass: f.mass, density: f.density, color: f.color,
        type: 'debris', glow: 0.1, position: f.position, velocity: f.velocity,
        evolutionEjecta: !!f.evolutionEjecta
      });
      frag.trail.push(frag.position.clone());
    }
    pendingFragments.length = 0;
  }
  /* 合并/新生碎片后立刻重算加速度，避免用旧加速度做半步踢动、破坏动量守恒 */
  if (merged) computeAccelerations();
  return merged;
}

function mergeBodies(a, b) {
  const big = a.mass >= b.mass ? a : b;
  const small = big === a ? b : a;
  const m1 = a.mass, m2 = b.mass;
  const total = m1 + m2;
  const px = (a.position.x * m1 + b.position.x * m2) / total;
  const py = (a.position.y * m1 + b.position.y * m2) / total;
  const pz = (a.position.z * m1 + b.position.z * m2) / total;
  const vx = (a.velocity.x * m1 + b.velocity.x * m2) / total;
  const vy = (a.velocity.y * m1 + b.velocity.y * m2) / total;
  const vz = (a.velocity.z * m1 + b.velocity.z * m2) / total;
  const impact = Math.sqrt(
    (a.velocity.x - b.velocity.x) * (a.velocity.x - b.velocity.x) +
    (a.velocity.y - b.velocity.y) * (a.velocity.y - b.velocity.y) +
    (a.velocity.z - b.velocity.z) * (a.velocity.z - b.velocity.z)
  );
  const bhMerge = isBH(a) && isBH(b);

  /* 碎片预算：撞击越猛、被撞体越重，抛出的物质越多 */
  let fragCount = 0;
  let fragMass = 0;
  if (flags.fragments && !bhMerge && small.mass > 1.2 && small.type !== 'debris' &&
      world.bodies.length + pendingFragments.length < MAX_BODIES - 16) {
    const frac = clamp(0.1 + impact * 0.006, 0.1, 0.34);
    fragMass = Math.min(small.mass * frac, total * 0.3);
    fragCount = Math.round(clamp(3 + Math.cbrt(small.mass) * 1.5, 3, 12));
  }
  const coreMass = Math.max(total * 0.5, total - fragMass);
  const spilled = total - coreMass;

  big.setMass(coreMass, false);
  big.rigidbody.transform.position.set(px, py, pz);
  big.rigidbody.transform.markDirty();
  big.flash = 1;
  big.orbit = null;
  big.properTime = Math.max(a.properTime, b.properTime);
  if (bhMerge) {
    makeDisk(big);
    addRipple(big.position, 2.2);
    showSubtitle('⚫ 黑洞合并 · 引力波涟漪向外扩散', 'event');
  }
  small.alive = false;

  if (spilled > 1e-4 && fragCount > 0) {
    const per = spilled / fragCount;
    /* 抛射速度对齐核心的逃逸速度：一部分碎片飞散，一部分回落形成碎屑环 */
    const rSpawn = big.radius * 1.32 + 0.2;
    const vEsc = Math.sqrt((2 * G * coreMass) / Math.max(rSpawn, 0.35));
    const burst = clamp(vEsc * 0.9 + impact * 0.03, 1.2, 60);
    const dirs = [];
    let mx = 0, my = 0, mz = 0;
    for (let i = 0; i < fragCount; i++) {
      const th = Math.random() * TAU;
      const ph = Math.acos(Math.random() * 2 - 1);
      const dx = Math.sin(ph) * Math.cos(th);
      const dy = Math.cos(ph);
      const dz = Math.sin(ph) * Math.sin(th);
      const sp = burst * rand(0.55, 1.45);
      dirs.push([dx, dy, dz, sp]);
      mx += dx * sp; my += dy * sp; mz += dz * sp;
    }
    mx /= fragCount; my /= fragCount; mz /= fragCount;
    /* 核心速度补偿碎片平均动量，保证总动量守恒 */
    big.rigidbody.velocity.set(
      vx - (spilled / coreMass) * mx,
      vy - (spilled / coreMass) * my,
      vz - (spilled / coreMass) * mz
    );
    for (let i = 0; i < fragCount; i++) {
      const d = dirs[i];
      pendingFragments.push({
        mass: per,
        density: small.density,
        color: Math.random() > 0.62 ? big.color : small.color,
        position: new Vector3(
          px + d[0] * rSpawn,
          py + d[1] * rSpawn,
          pz + d[2] * rSpawn
        ),
        velocity: new Vector3(vx + d[0] * d[3], vy + d[1] * d[3], vz + d[2] * d[3])
      });
    }
  } else {
    big.rigidbody.velocity.set(vx, vy, vz);
  }

  world.collisions++;
  spawnFlash(px, py, pz, small.color, big.color, Math.min(52, 18 + small.radius * 4));

  if (selected === small) selected = big;
  if (camera.follow === small) camera.follow = big;
  if (fragCount > 0) toast('碰撞碎裂：' + small.name + ' 解体为 ' + fragCount + ' 块碎片');
  else if (total > 200) toast('碰撞合并：' + small.name + ' → ' + big.name);
  evolveBody(big);
  uiDirty = true;
}

/* ================= SECTION: particles ================= */
function spawnFlash(x, y, z, c1, c2, count) {
  for (let i = 0; i < count; i++) {
    const th = Math.random() * TAU;
    const ph = Math.acos(Math.random() * 2 - 1);
    const sp = rand(2, 16);
    world.particles.push({
      x: x, y: y, z: z,
      vx: Math.sin(ph) * Math.cos(th) * sp,
      vy: Math.cos(ph) * sp * 0.7,
      vz: Math.sin(ph) * Math.sin(th) * sp,
      life: 1,
      decay: rand(0.5, 1.4),
      color: Math.random() > 0.5 ? c1 : c2,
      size: rand(0.4, 1.6)
    });
  }
  if (world.particles.length > 900) world.particles.splice(0, world.particles.length - 900);
}

function updateParticles(dt) {
  const ps = world.particles;
  for (let i = ps.length - 1; i >= 0; i--) {
    const p = ps[i];
    p.x += p.vx * dt;
    p.y += p.vy * dt;
    p.z += p.vz * dt;
    p.vx *= 0.985; p.vy *= 0.985; p.vz *= 0.985;
    p.life -= p.decay * dt;
    if (p.life <= 0) ps.splice(i, 1);
  }
}

/* ================= SECTION: black hole / relativity effects ================= */
function tidalRadius(bh, v) { return bh.radius * 5 + v.radius * 1.6 + 1.2; }

function spawnJet(bh) {
  const dir = Math.random() < 0.5 ? 1 : -1;
  const p = bh.position;
  jetParticles.push({
    x: p.x + rand(-bh.radius * 0.3, bh.radius * 0.3),
    y: p.y + dir * bh.radius * 0.9,
    z: p.z + rand(-bh.radius * 0.3, bh.radius * 0.3),
    vx: rand(-3, 3), vy: dir * rand(35, 65), vz: rand(-3, 3),
    life: rand(1.2, 2.4), maxLife: 2.4, size: rand(0.5, 1.4)
  });
}
function updateJets(dt) {
  for (let i = 0; i < world.bodies.length; i++) {
    const bh = world.bodies[i];
    if (!bh.alive || !isBH(bh)) continue;
    if (Math.random() < 0.55) { spawnJet(bh); spawnJet(bh); }
  }
  for (let i = jetParticles.length - 1; i >= 0; i--) {
    const p = jetParticles[i];
    p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt;
    p.vy *= 0.994;
    p.life -= dt;
    if (p.life <= 0) jetParticles.splice(i, 1);
  }
  while (jetParticles.length > 420) jetParticles.shift();
}

function spawnTidalParticle(bh, v) {
  const p = v.position.clone().add(V3(rand(-v.radius, v.radius), rand(-v.radius * 0.35, v.radius * 0.35), rand(-v.radius, v.radius)));
  const outward = p.clone().sub(bh.position);
  const d = Math.max(outward.length(), 0.1);
  outward.mul(1 / d);
  const tangent = V3(-outward.z, rand(-0.25, 0.25), outward.x).normalize();
  const orbitV = orbitVel(bh.mass, d) * rand(0.65, 1.15);
  const vel = v.velocity.clone().addScaled(tangent, orbitV).addScaled(outward, rand(2, 8));
  world.particles.push({
    x: p.x, y: p.y, z: p.z, vx: vel.x, vy: vel.y, vz: vel.z,
    life: 1, decay: rand(0.4, 1.1), color: v.color, size: rand(0.4, 1.3)
  });
  if (world.particles.length > 900) world.particles.splice(0, world.particles.length - 900);
}
function checkTidal() {
  if (!flags.tidal) return;
  for (let i = 0; i < world.bodies.length; i++) {
    const bh = world.bodies[i];
    if (!bh.alive || !isBH(bh)) continue;
    for (let j = 0; j < world.bodies.length; j++) {
      const v = world.bodies[j];
      if (v === bh || !v.alive || isBH(v) || v.type === 'debris' || v.tearing > 0) continue;
      if (v.mass > bh.mass * 0.12) continue;
      if (bh.position.distanceTo(v.position) < tidalRadius(bh, v)) {
        v.tearing = 1;
        v.tearTarget = bh;
        v.tearMass0 = v.mass;
        addRipple(v.position, 0.7);
        showSubtitle('⚠ ' + v.name + ' 进入潮汐半径，正在被撕碎', 'event');
      }
    }
  }
}
function updateTidal(dtReal, dtSim) {
  const removed = [];
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    if (!b.alive || !b.tearing) continue;
    const bh = b.tearTarget;
    if (!bh || !bh.alive) { b.tearing = 0; b.tearTarget = null; continue; }
    const toBH = bh.position.clone().sub(b.position);
    const d = Math.max(toBH.length(), 0.05);
    toBH.mul(1 / d);
    b.position.addScaled(toBH, Math.min(3, dtSim * 2.2));
    const n = 2 + Math.floor(Math.random() * 3);
    for (let k = 0; k < n; k++) spawnTidalParticle(bh, b);
    const next = Math.max(0.001, b.mass * Math.pow(0.97, dtSim * 6));
    b.setMass(next, false);
    if (d < bh.radius * 1.15 || (b.tearMass0 > 0 && b.mass < b.tearMass0 * 0.12)) {
      b.alive = false;
      removed.push(b);
      addRipple(b.position, 0.9);
    }
  }
  if (removed.length) {
    world.bodies = world.bodies.filter(b => b.alive);
    if (selected && !selected.alive) { selected = null; camera.follow = null; }
    if (camera.follow && !camera.follow.alive) camera.follow = null;
    showSubtitle('☄ ' + removed.length + ' 个天体被黑洞潮汐撕裂', 'event');
    uiDirty = true;
    updatePrediction();
    refreshInspector();
  }
}
function updateGWaves() {
  for (let i = gwRipples.length - 1; i >= 0; i--) {
    if (world.simTime - gwRipples[i].t > 8) gwRipples.splice(i, 1);
  }
}

/* ================= SECTION: trails ================= */
const _trailDir = new Vector3();

/* 采样频率随速度与曲率自适应：速度快、转弯急就密，慢就疏 */
function sampleTrails() {
  const bodies = world.bodies;
  for (let i = 0; i < bodies.length; i++) {
    const b = bodies[i];
    if (!flags.trails) { b.trail.length = 0; b.trailDir = null; continue; }

    const speed = b.velocity.length();
    let cap = b.mass > 200 ? 150 : b.mass > 2 ? 110 : 26;
    if (speed > 60) cap = Math.min(210, Math.round(cap * 1.5));

    if (!b.trail.length) {
      b.trail.push(b.position.clone());
      b.trailAt = world.simTime;
      b.trailDir = b.velocity.clone().normalize();
      continue;
    }

    if (speed < 1e-4) continue;
    _trailDir.copy(b.velocity);
    _trailDir.mul(1 / speed);

    let turn = Math.PI;
    if (b.trailDir && b.trailDir.lengthSq() > 0.5) {
      turn = Math.acos(clamp(b.trailDir.dot(_trailDir), -1, 1));
    }

    const last = b.trail[b.trail.length - 1];
    const moved = b.position.distanceTo(last);
    const dt = world.simTime - b.trailAt;

    const timeHit = dt > 0.9;
    const distHit = moved > 14 && dt > 0.06;
    const turnHit = turn > 0.16 && dt > 0.06;

    if (timeHit || distHit || turnHit) {
      b.trail.push(b.position.clone());
      if (b.trail.length > cap) b.trail.splice(0, b.trail.length - cap);
      b.trailAt = world.simTime;
      if (b.trailDir) b.trailDir.copy(_trailDir);
      else b.trailDir = _trailDir.clone();
    }
  }
}


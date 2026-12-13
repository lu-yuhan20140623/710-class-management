'use strict';

/* ================= SECTION: celestial evolution module ================= */
/* 独立天体演化模块：只读写 allowed 字段，不碰 position / velocity / 加速度 / 度规 */
const EVOLUTION_CONFIG = {
  yearsPerSimSecond: 5e5,       // 默认 1 模拟秒 ≈ 5×10^5 真实年
  defaultSpeed: 1,
  maxSpeed: 1e9,
  maxDt: 0.5,
  radiusContractionSeconds: 8,
  minDilation: 0.02,
  maxDilation: 1,
  minMass: 0.001,
  maxMass: 1e9,
  minRadius: 0.05,
  maxRadius: 5000,
  minTemp: 1,
  maxTemp: 1e10,
  minLuminosity: 1e-12,
  maxLuminosity: 1e12,
  maxDensity: 1e12,
  lifetimeKYears: 1e10,
  hIgnition: 1e7,
  protoIgnition: 1e6,
  heIgnition: 1e8,
  advancedIgnition: 6e8,
  maxHistory: 24,
  maxWarnings: 8,
  maxEvents: 48,
  maxTransitionsPerFrame: 32
};

/* evolveSpeed 独立于「时间流速」，由底部滑块控制 */
let evolveSpeed = EVOLUTION_CONFIG.defaultSpeed;
let evolutionFrameId = 0;
const evolutionEvents = [];
const evolutionEventKeys = new Map();

const FUEL_KEYS = ['h', 'he', 'c', 'ne', 'o', 'si', 'iron'];
const ADVANCED_ELEMENTS = ['h', 'he', 'c', 'ne', 'o', 'si'];
const ADVANCED_RATIO = [1, 0.1, 0.01, 0.001, 0.0005, 0.0001];

const STAGE_LABELS = {
  molecular_cloud: '分子云', dissipated: '已消散', protostar: '原恒星',
  main_sequence: '主序星', subgiant: '次巨星', red_giant: '红巨星',
  helium_burning_giant: '氦燃烧巨星', asymptotic_giant: '渐近巨星支',
  red_supergiant: '红超巨星', advanced_burning: '洋葱式燃烧',
  iron_core: '铁核', core_collapse: '核心坍缩', supernova: '超新星',
  white_dwarf: '白矮星', neutron_star: '中子星', black_hole: '黑洞',
  brown_dwarf: '褐矮星',
  protoplanetary_disk: '原行星盘', planetesimals: '星子', protoplanet: '原行星',
  planet: '行星', molten_surface: '熔融表面', crust_formation: '地壳形成',
  geologically_active: '地质活跃', cooling: '冷却中', dead: '寂灭',
  gas_protoplanet: '气态原行星', gas_giant: '气态巨行星', cooling_gas_giant: '冷却气态巨星',
  icy_body: '冰质天体', comet: '彗星', active_comet: '活跃彗星', depleted_comet: '熄灭彗星',
  asteroid: '小行星', moon: '卫星'
};

function evoFinite(v, fallback) {
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}
function evoClamp(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }
function massSolar(b) { return Math.max(0.000001, b.mass / M_UNIT); }
function yearsToSim(years) { return Math.max(1e-9, evoFinite(years, 1e6) / EVOLUTION_CONFIG.yearsPerSimSecond); }
function simToYears(sec) { return Math.max(0, evoFinite(sec, 0) * EVOLUTION_CONFIG.yearsPerSimSecond); }
/* 膨胀阶段时长 = 收缩时长的 1.5 倍，1× 下约 12 秒 */
function expansionDuration() { return EVOLUTION_CONFIG.radiusContractionSeconds * 1.5; }
function stageLabel(stage) { return STAGE_LABELS[stage] || stage || '—'; }

function colorFromTemperature(kelvin) {
  const k = evoClamp(kelvin, EVOLUTION_CONFIG.minTemp, EVOLUTION_CONFIG.maxTemp);
  if (k < 3000) return '#ff7043';
  if (k < 5200) return '#ff9b62';
  if (k < 7000) return '#ffd479';
  if (k < 11000) return '#dff0ff';
  return '#a8e0ff';
}

function fallbackStageFor(b) {
  if (isBH(b)) return 'black_hole';
  if (b.type === 'neutronstar') return 'neutron_star';
  if (b.type === 'whitedwarf' || b.type === 'compact') return 'white_dwarf';
  if (b.type === 'brown_dwarf') return 'brown_dwarf';
  if (b.type === 'redgiant') return 'red_giant';
  if (b.type === 'reddwarf' || b.type === 'star' || b.type === 'bluegiant') return 'main_sequence';
  if (b.type === 'protostar') return 'protostar';
  if (b.type === 'cloud') return 'molecular_cloud';
  if (b.type === 'debris' || b.type === 'belt') return 'asteroid';
  if (b.type === 'moon') return 'moon';
  return 'planet';
}

function categoryForStage(stage, b) {
  if (stage === 'molecular_cloud' || stage === 'dissipated' || stage === 'protoplanetary_disk') return 'cloud';
  if (stage === 'white_dwarf' || stage === 'neutron_star' || stage === 'black_hole') return 'compact';
  if (stage === 'asteroid' || stage === 'comet' || stage === 'active_comet' ||
      stage === 'depleted_comet' || stage === 'planetesimals') return 'asteroid';
  if (stage === 'moon') return 'moon';
  if (stage === 'planet' || stage === 'molten_surface' || stage === 'crust_formation' ||
      stage === 'geologically_active' || stage === 'cooling' || stage === 'dead' ||
      stage === 'gas_protoplanet' || stage === 'gas_giant' || stage === 'cooling_gas_giant' ||
      stage === 'icy_body' || stage === 'protoplanet') return 'planet';
  if (b && b.type === 'core') return 'artificial';
  return 'star';
}

function initialFuel(stage, b) {
  const fuel = { h: 0, he: 0, c: 0, ne: 0, o: 0, si: 0, iron: 0 };
  if (stage === 'main_sequence' || stage === 'protostar' || stage === 'subgiant' ||
      stage === 'red_giant' || stage === 'red_supergiant') {
    fuel.h = stage === 'subgiant' ? 0.1 : 1;
    fuel.he = stage === 'subgiant' ? 0.6 : 0;
  } else if (stage === 'helium_burning_giant' || stage === 'asymptotic_giant') {
    fuel.he = 1 - Math.min(0.6, massSolar(b) / 30);
  } else if (stage === 'advanced_burning' || stage === 'iron_core' ||
             stage === 'core_collapse' || stage === 'supernova') {
    for (let i = 0; i < ADVANCED_ELEMENTS.length; i++) fuel[ADVANCED_ELEMENTS[i]] = ADVANCED_RATIO[i];
    if (stage === 'iron_core' || stage === 'core_collapse' || stage === 'supernova') fuel.iron = 0.9;
  } else if (stage === 'white_dwarf') {
    fuel.c = 0.6; fuel.o = 0.4;
  } else if (stage === 'neutron_star' || stage === 'black_hole') {
    fuel.ne = 0.25; fuel.si = 0.25; fuel.iron = 0.5;
  }
  return fuel;
}

function makeEvolutionState(b, opts) {
  const stage = fallbackStageFor(b);
  const compact = stage === 'white_dwarf' || stage === 'neutron_star' || stage === 'black_hole';
  const evo = {
    category: categoryForStage(stage, b),
    stage: stage,
    stageAge: 0,
    totalAge: 0,
    coreTemp: isStarLike(b) || compact ? EVOLUTION_CONFIG.hIgnition * 1.5 : evoFinite(b.temperature, 100),
    surfTemp: evoFinite(b.temperature, isStarLike(b) ? 5772 : 120),
    luminosity: evoFinite(b.luminosity, isStarLike(b) ? 1 : 0.001),
    fuel: initialFuel(stage, b),
    structure: { coreMass: 0, coreFraction: 0, shellBurning: false, degenerate: compact, burnIndex: 0, burnStartedAt: 0 },
    spin: isBH(b) ? 0.9 : (compact ? 0.6 : 0.3),
    bField: stage === 'neutron_star' ? 1e12 : (stage === 'white_dwarf' ? 1e5 : 0),
    nextStage: '',
    flags: {},
    contraction: null,
    history: [],
    warnings: [],
    stableFallback: false,
    lastStable: null,
    initialMass: b.mass,
    /* 预设基线：初始阶段只围绕原始半径/温度/光度缓慢演化，不覆盖预设外观 */
    initialRadius: evoFinite(b.radius, 2),
    initialTemperature: evoFinite(b.temperature, isStarLike(b) ? 5772 : 120),
    initialLuminosity: evoFinite(b.luminosity, isStarLike(b) ? 1 : 0.001),
    initialColor: typeof b.color === 'string' ? b.color : '#7fd8ff',
    accretionRate: 0,
    accretionComposition: 'h',
    transitionFrame: -1,
    eventKeys: {}
  };
  const incoming = opts && opts.evolution;
  if (incoming && typeof incoming === 'object') mergeEvolutionState(evo, incoming);
  if (!EVOLUTION_STAGES[evo.stage]) evo.stage = stage;
  evo.nextStage = EVOLUTION_STAGES[evo.stage] ? EVOLUTION_STAGES[evo.stage].nextStage : '';
  setSurface(b, evo.surfTemp, false);
  setLuminosity(b, evo.luminosity);
  return evo;
}

function mergeEvolutionState(target, src) {
  const scalars = ['category', 'stage', 'stageAge', 'totalAge', 'coreTemp', 'surfTemp',
    'luminosity', 'spin', 'bField', 'nextStage', 'initialMass', 'initialRadius',
    'initialTemperature', 'initialLuminosity', 'accretionRate', 'accretionComposition'];
  for (let i = 0; i < scalars.length; i++) {
    const k = scalars[i];
    if (src[k] === undefined) continue;
    if (k === 'category' || k === 'stage' || k === 'nextStage' || k === 'accretionComposition') {
      if (typeof src[k] === 'string') target[k] = src[k];
    } else {
      const n = Number(src[k]);
      if (Number.isFinite(n)) target[k] = n;
    }
  }
  if (typeof src.initialColor === 'string') target.initialColor = src.initialColor;
  if (src.fuel && typeof src.fuel === 'object') {
    for (let i = 0; i < FUEL_KEYS.length; i++) {
      const k = FUEL_KEYS[i];
      const n = Number(src.fuel[k]);
      if (Number.isFinite(n)) target.fuel[k] = evoClamp(n, 0, 1);
    }
  }
  if (src.structure && typeof src.structure === 'object') {
    for (const k in target.structure) {
      if (typeof src.structure[k] === 'boolean') target.structure[k] = src.structure[k];
      else if (Number.isFinite(Number(src.structure[k]))) target.structure[k] = Number(src.structure[k]);
    }
  }
  if (src.flags && typeof src.flags === 'object') {
    for (const k in src.flags) {
      if (typeof src.flags[k] === 'boolean' || Number.isFinite(Number(src.flags[k]))) {
        target.flags[k] = src.flags[k];
      }
    }
  }
  if (src.contraction && typeof src.contraction === 'object') {
    const c = {
      active: !!src.contraction.active,
      from: evoFinite(src.contraction.from, 0),
      target: evoFinite(src.contraction.target, 0),
      elapsed: evoFinite(src.contraction.elapsed, 0),
      duration: evoFinite(src.contraction.duration, 0)
    };
    target.contraction = c.active && c.from > 0 && c.target > 0 && c.duration > 0 ? c : null;
  }
  if (Array.isArray(src.history)) target.history = src.history.slice(-EVOLUTION_CONFIG.maxHistory);
  if (Array.isArray(src.warnings)) target.warnings = src.warnings.slice(-EVOLUTION_CONFIG.maxWarnings);
  if (typeof src.stableFallback === 'boolean') target.stableFallback = src.stableFallback;
  if (src.lastStable && typeof src.lastStable === 'object') target.lastStable = src.lastStable;
}

function pushEvolutionEvent(o) {
  const ev = {
    time: evoFinite(o.time, world.simTime),
    bodyId: evoFinite(o.bodyId, 0),
    bodyName: o.bodyName || '—',
    category: o.category || 'star',
    fromStage: o.fromStage || '',
    toStage: o.toStage || '',
    eventName: o.eventName || 'transition',
    reason: o.reason || '',
    payload: o.payload || {}
  };
  const key = ev.bodyId + '|' + ev.eventName + '|' + Math.round(ev.time * 50);
  if (evolutionEventKeys.has(key)) return false;
  evolutionEventKeys.set(key, true);
  if (evolutionEventKeys.size > 400) evolutionEventKeys.clear();
  evolutionEvents.push(ev);
  if (evolutionEvents.length > EVOLUTION_CONFIG.maxEvents) evolutionEvents.shift();
  if (o.notice) {
    showSubtitle(o.notice, o.noticeType === 'event' ? 'event' : 'info');
    if (o.toast !== false) toast(o.notice);
  }
  if (typeof refreshEvolutionLog === 'function') refreshEvolutionLog();
  return true;
}

function warnEvolution(b, message, eventName) {
  if (!b || !b.evolution) return;
  const evo = b.evolution;
  evo.warnings.push({ time: world.simTime, message: String(message).slice(0, 160) });
  if (evo.warnings.length > EVOLUTION_CONFIG.maxWarnings) evo.warnings.shift();
  pushEvolutionEvent({
    time: world.simTime, bodyId: b.id, bodyName: b.name, category: evo.category,
    fromStage: evo.stage, toStage: evo.stage, eventName: eventName || 'warning',
    reason: String(message), payload: { message: String(message) }
  });
}

function snapshotStable(b) {
  const evo = b && b.evolution;
  if (!evo) return;
  evo.lastStable = {
    stage: evo.stage, stageAge: evo.stageAge, totalAge: evo.totalAge,
    mass: b.mass, density: b.density, radius: b.radius,
    temperature: b.temperature, luminosity: b.luminosity, color: b.color,
    type: b.type, coreTemp: evo.coreTemp, surfTemp: evo.surfTemp,
    fuel: Object.assign({}, evo.fuel)
  };
}

function stableFallback(b, reason) {
  const evo = b && b.evolution;
  if (!evo) return;
  evo.contraction = null;
  const s = evo.lastStable;
  if (s && EVOLUTION_STAGES[s.stage]) {
    evo.stage = s.stage;
    evo.stageAge = evoFinite(s.stageAge, 0);
    evo.totalAge = evoFinite(s.totalAge, evo.totalAge);
    evo.coreTemp = evoFinite(s.coreTemp, evo.coreTemp);
    evo.surfTemp = evoFinite(s.surfTemp, evo.surfTemp);
    evo.fuel = Object.assign({}, initialFuel(evo.stage, b), s.fuel || {});
    const m = evoFinite(s.mass, 0);
    if (m >= EVOLUTION_CONFIG.minMass) b.setMass(evoClamp(m, EVOLUTION_CONFIG.minMass, EVOLUTION_CONFIG.maxMass), false);
    const d = evoFinite(s.density, 0);
    if (s.density > 0) b.density = evoClamp(d, 1e-6, EVOLUTION_CONFIG.maxDensity);
    const r = evoFinite(s.radius, 0);
    if (s.radius > 0) b.radius = evoClamp(r, EVOLUTION_CONFIG.minRadius, EVOLUTION_CONFIG.maxRadius);
    setSurface(b, evo.surfTemp, false);
    if (typeof s.color === 'string') b.color = s.color;
    setLuminosity(b, evoFinite(s.luminosity, 0.001));
    reclassifyFromEvolution(b);
  }
  evo.stableFallback = true;
  pushEvolutionEvent({
    time: world.simTime, bodyId: b.id, bodyName: b.name, category: evo.category,
    fromStage: evo.stage, toStage: evo.stage, eventName: 'stable_fallback',
    reason: String(reason || '数值异常'), payload: { message: String(reason || '') }
  });
  uiDirty = true;
}

function sanitizeEvolutionState(b) {
  const evo = b && b.evolution;
  if (!evo) return;
  let bad = false;
  if (!Number.isFinite(b.mass) || b.mass <= 0) {
    warnEvolution(b, '质量异常，已回退到安全值', 'warning');
    b.setMass(EVOLUTION_CONFIG.minMass, false);
    bad = true;
  }
  if (!Number.isFinite(b.radius) || b.radius <= 0) {
    warnEvolution(b, '半径异常，已按质量重建', 'warning');
    b.radius = evoClamp(Math.cbrt(b.mass / ((4 / 3) * Math.PI * Math.max(b.density, 1e-6))),
      EVOLUTION_CONFIG.minRadius, EVOLUTION_CONFIG.maxRadius);
    bad = true;
  }
  if (!Number.isFinite(b.density) || b.density <= 0) {
    warnEvolution(b, '密度异常，已按质量/半径重建', 'warning');
    b.density = evoClamp(b.mass / ((4 / 3) * Math.PI * Math.pow(Math.max(b.radius, 0.05), 3)),
      1e-6, EVOLUTION_CONFIG.maxDensity);
    bad = true;
  }
  if (!Number.isFinite(b.temperature)) {
    warnEvolution(b, '表面温度异常，已回退到稳定值', 'warning');
    b.temperature = evo.surfTemp;
    bad = true;
  }
  evo.stageAge = evoClamp(evoFinite(evo.stageAge, 0), 0, 1e12);
  evo.totalAge = evoClamp(evoFinite(evo.totalAge, 0), 0, 1e12);
  evo.coreTemp = evoClamp(evoFinite(evo.coreTemp, 1), EVOLUTION_CONFIG.minTemp, EVOLUTION_CONFIG.maxTemp);
  evo.surfTemp = evoClamp(evoFinite(evo.surfTemp, 1), EVOLUTION_CONFIG.minTemp, EVOLUTION_CONFIG.maxTemp);
  const lum = evoFinite(evo.luminosity, 0.001);
  if (!Number.isFinite(Number(evo.luminosity)) || lum > EVOLUTION_CONFIG.maxLuminosity) {
    warnEvolution(b, '光度超出安全范围，已钳制', 'warning');
    bad = true;
  }
  setLuminosity(b, lum);
  for (let i = 0; i < FUEL_KEYS.length; i++) {
    const k = FUEL_KEYS[i];
    const f = evoFinite(evo.fuel[k], 0);
    if (f < 0 || f > 1 || !Number.isFinite(Number(evo.fuel[k]))) {
      warnEvolution(b, '燃料 ' + k + ' 异常，已钳制为 0—1', 'warning');
      bad = true;
    }
    evo.fuel[k] = evoClamp(f, 0, 1);
  }
  evo.spin = evoClamp(evoFinite(evo.spin, 0), 0, 1);
  evo.bField = evoClamp(evoFinite(evo.bField, 0), 0, 1e18);
  if (!EVOLUTION_STAGES[evo.stage]) {
    warnEvolution(b, '未知阶段 ' + String(evo.stage) + '，已回退', 'warning');
    evo.stage = fallbackStageFor(b);
    bad = true;
  }
  if (!Array.isArray(evo.history)) evo.history = [];
  if (!Array.isArray(evo.warnings)) evo.warnings = [];
  if (!evo.flags || typeof evo.flags !== 'object') evo.flags = {};
  if (!evo.structure || typeof evo.structure !== 'object') evo.structure = {};
  if (evo.contraction && typeof evo.contraction === 'object') {
    const c = evo.contraction;
    if (!c.active) evo.contraction = null;
    else {
      c.from = evoClamp(evoFinite(c.from, 0), EVOLUTION_CONFIG.minRadius, EVOLUTION_CONFIG.maxRadius);
      c.target = evoClamp(evoFinite(c.target, 0), EVOLUTION_CONFIG.minRadius, EVOLUTION_CONFIG.maxRadius);
      c.elapsed = evoClamp(evoFinite(c.elapsed, 0), 0, 1e6);
      c.duration = evoClamp(evoFinite(c.duration, 0), 1e-3, 1e6);
    }
  } else evo.contraction = null;
  if (bad) stableFallback(b, '演化数值安全兜底');
}

function setMassSafe(b, value) {
  const v = evoFinite(value, NaN);
  if (!Number.isFinite(v) || v <= 0) {
    warnEvolution(b, '质量写入被拒绝：非正值', 'warning');
    stableFallback(b, '非法质量');
    return;
  }
  const m = evoClamp(v, EVOLUTION_CONFIG.minMass, EVOLUTION_CONFIG.maxMass);
  if (m !== v) warnEvolution(b, '质量已钳制到安全区间', 'warning');
  b.setMass(m, false);
}

function setRadiusSafe(b, value) {
  const v = evoFinite(value, NaN);
  if (!Number.isFinite(v) || v <= 0) {
    warnEvolution(b, '半径写入被拒绝：非正值', 'warning');
    stableFallback(b, '非法半径');
    return;
  }
  const r = evoClamp(v, EVOLUTION_CONFIG.minRadius, EVOLUTION_CONFIG.maxRadius);
  b.radius = r;
  const d = b.mass / ((4 / 3) * Math.PI * Math.pow(r, 3));
  b.density = evoClamp(d, 1e-6, EVOLUTION_CONFIG.maxDensity);
}

/* 阶段切换导致的显著缩小按演化时间平滑过渡，避免一帧内从巨星缩成致密残骸 */
function startRadiusContraction(b, targetRadius, duration) {
  const evo = b && b.evolution;
  const target = evoFinite(targetRadius, 0);
  if (!evo || target <= 0) return;
  const from = evoFinite(b.radius, target);
  if (from <= target * 1.02) {
    evo.contraction = null;
    setRadiusSafe(b, target);
    return;
  }
  evo.contraction = {
    active: true,
    from: from,
    target: evoClamp(target, EVOLUTION_CONFIG.minRadius, EVOLUTION_CONFIG.maxRadius),
    elapsed: 0,
    duration: evoClamp(evoFinite(duration, EVOLUTION_CONFIG.radiusContractionSeconds), 0.1, 60)
  };
}
function applyRadiusContraction(b, dt) {
  const evo = b && b.evolution;
  const c = evo && evo.contraction;
  if (!c || !c.active) return false;
  c.elapsed = evoClamp(c.elapsed + Math.max(0, evoFinite(dt, 0)), 0, c.duration);
  const p = c.duration > 0 ? c.elapsed / c.duration : 1;
  const eased = p * p * (3 - 2 * p);
  setRadiusSafe(b, lerp(c.from, c.target, eased));
  if (p >= 1) {
    setRadiusSafe(b, c.target);
    evo.contraction = null;
  }
  return true;
}

function setSurface(b, kelvin, applyColor) {
  const k = evoClamp(evoFinite(kelvin, 100), EVOLUTION_CONFIG.minTemp, EVOLUTION_CONFIG.maxTemp);
  b.temperature = k;
  if (b.evolution) b.evolution.surfTemp = k;
  /* 默认不改色：只有阶段切换/显式要求时才把色温映射到颜色 */
  if (applyColor === true) b.color = colorFromTemperature(k);
}

function setCoreTemp(b, kelvin) {
  if (!b.evolution) return;
  b.evolution.coreTemp = evoClamp(evoFinite(kelvin, 1), EVOLUTION_CONFIG.minTemp, EVOLUTION_CONFIG.maxTemp);
}

function setLuminosity(b, value) {
  const l = evoClamp(evoFinite(value, 0.001), EVOLUTION_CONFIG.minLuminosity, EVOLUTION_CONFIG.maxLuminosity);
  b.luminosity = l;
  if (b.evolution) b.evolution.luminosity = l;
}

function setFuel(b, patch) {
  const evo = b.evolution;
  if (!evo) return;
  for (const k in patch) {
    if (FUEL_KEYS.indexOf(k) < 0) continue;
    const v = evoFinite(patch[k], 0);
    evo.fuel[k] = evoClamp(v, 0, 1);
  }
}

/* 晚期恒星连续抛射：粒子按时间冒泡，碎片按累积失质量成对释放 */
function emitContinuousEjecta(b, lostMass, dt, color) {
  if (!(lostMass > 0) || !b.evolution) return;
  const evo = b.evolution;
  evo.flags.windMassAccumulator = evoFinite(evo.flags.windMassAccumulator, 0) + lostMass;
  evo.flags.windPuffTimer = evoFinite(evo.flags.windPuffTimer, 0) + dt;
  if (evo.flags.windPuffTimer >= 2) {
    evo.flags.windPuffTimer = 0;
    spawnFlash(b.position.x, b.position.y, b.position.z, color, '#ffd479', 3);
  }
  const threshold = Math.max(2, evoFinite(evo.initialMass, b.mass) * 0.005);
  let batches = 0;
  while (evo.flags.windMassAccumulator >= threshold && batches < 2) {
    const speed = clamp(Math.sqrt((2 * G * b.mass) / Math.max(b.radius, 0.5)) * 1.15, 10, 160);
    const emitted = spawnBalancedFragments(b, threshold, 2, color, speed, Math.max(b.radius * 3, 4));
    if (!emitted) { evo.flags.windMassAccumulator = 0; break; }
    evo.flags.windMassAccumulator -= threshold;
    batches++;
  }
}

function reclassifyFromEvolution(b) {
  if (!b || !b.alive) return;
  evolveBody(b, true);
  uiDirty = true;
}

function transitionStage(b, to, reason, payload) {
  const evo = b && b.evolution;
  if (!evo || !EVOLUTION_STAGES[to]) return false;
  const from = evo.stage;
  if (from === to || evo.transitionFrame === evolutionFrameId) return false;
  const radiusBefore = evoFinite(b.radius, 0);
  const recent = evo.history.slice(-3).some(h => h.toStage === to || h.fromStage === to);
  if (recent) {
    warnEvolution(b, '检测到阶段循环切换，已保持上一稳定阶段', 'stable_fallback');
    stableFallback(b, '阶段循环');
    return false;
  }
  const fromStage = EVOLUTION_STAGES[from];
  if (fromStage && fromStage.onExit) fromStage.onExit(b, to, reason, payload);
  evo.stage = to;
  evo.stageAge = 0;
  evo.transitionFrame = evolutionFrameId;
  evo.nextStage = EVOLUTION_STAGES[to].nextStage || '';
  evo.category = EVOLUTION_STAGES[to].category || evo.category;
  const toStage = EVOLUTION_STAGES[to];
  if (toStage.onEnter) toStage.onEnter(b, from, reason, payload);
  reclassifyFromEvolution(b);
  /* 分类仍走唯一入口；这里只把突然变小的半径还原并交给平滑收缩处理 */
  if (radiusBefore > 0 && b.radius < radiusBefore * 0.8) {
    const targetRadius = b.radius;
    setRadiusSafe(b, radiusBefore);
    startRadiusContraction(b, targetRadius, EVOLUTION_CONFIG.radiusContractionSeconds);
  }
  const event = {
    time: world.simTime, bodyId: b.id, bodyName: b.name, category: evo.category,
    fromStage: from, toStage: to, eventName: toStage.eventName || 'transition',
    reason: reason || '', payload: payload || {},
    notice: toStage.notice || (evo.category === 'star' && !toStage.silent)
      ? (toStage.notice || '✦ ' + b.name + ' → ' + stageLabel(to)) : false,
    noticeType: toStage.noticeType || 'info',
    toast: toStage.toast !== false
  };
  pushEvolutionEvent(event);
  evo.history.push({ time: world.simTime, fromStage: from, toStage: to, reason: reason || '' });
  if (evo.history.length > EVOLUTION_CONFIG.maxHistory) evo.history.shift();
  snapshotStable(b);
  return true;
}

/* ---------- 演化时钟与外部环境接口 ---------- */
function recentShockwaveNear(b) {
  for (let i = evolutionEvents.length - 1; i >= 0; i--) {
    const ev = evolutionEvents[i];
    if (world.simTime - ev.time > 4) break;
    if (ev.eventName !== 'supernova') continue;
    const p = ev.payload || {};
    if (!Number.isFinite(p.x)) continue;
    const dx = b.position.x - p.x, dy = b.position.y - p.y, dz = b.position.z - p.z;
    if (dx * dx + dy * dy + dz * dz < 120 * 120) return true;
  }
  return false;
}

function spectrumFromTemp(kelvin) {
  if (kelvin < 3700) return 'M';
  if (kelvin < 5200) return 'K';
  if (kelvin < 6000) return 'G';
  if (kelvin < 7500) return 'F';
  if (kelvin < 10000) return 'A';
  if (kelvin < 30000) return 'B';
  return 'O';
}

function getEvolutionContext(b, timeDilationFactor) {
  let nearest = null, best = Infinity;
  for (let i = 0; i < world.bodies.length; i++) {
    const o = world.bodies[i];
    if (o === b || !o.alive) continue;
    if (!isStarLike(o) && !isBH(o) && !(o.luminosity > 0.05)) continue;
    const d = b.position.distanceTo(o.position);
    if (d < best) { best = d; nearest = o; }
  }
  const dist = Number.isFinite(best) ? best : 1e6;
  const lum = nearest ? evoFinite(nearest.luminosity, 0) : 0;
  const radiationFlux = evoClamp(lum / (1 + dist * dist / 400), 0, 1e6);
  const tidalStrength = nearest ? evoClamp(nearest.mass / Math.max(1, dist * dist * dist), 0, 1e9) : 0;
  const tidalHeating = evoClamp((b.tearing > 0 ? 0.8 : 0) + tidalStrength * radiationFlux * 0.02, 0, 1);
  const accretionRate = b.disk ? 1e-6 : 0;
  const relativisticCorrection = {
    /* 只读量：直接继承引擎已有的相对论读数，不在这里二次求解时空 */
    compactRatio: isBH(b) ? evoClamp(schwarzschild(b.mass) / Math.max(b.radius, 0.05), 0, 1) : 0,
    lensing: !!flags.lens,
    tidal: !!flags.tidal,
    jets: !!b.disk
  };
  return {
    radiationFlux: radiationFlux,
    stellarDistance: dist,
    stellarSpectrum: nearest ? spectrumFromTemp(evoFinite(nearest.temperature, 5772)) : '—',
    tidalHeating: tidalHeating,
    tidalStrength: tidalStrength,
    accretionRate: accretionRate,
    accretionComposition: 'h',
    timeDilationFactor: evoClamp(evoFinite(timeDilationFactor, 1),
      EVOLUTION_CONFIG.minDilation, EVOLUTION_CONFIG.maxDilation),
    relativisticCorrection: relativisticCorrection,
    shockwave: recentShockwaveNear(b)
  };
}

/* ---------- 寿命与阶段时长 ---------- */
function mainSequenceLuminosityFromMass(m) {
  const mm = Math.max(0.05, m);
  return evoClamp(Math.pow(mm, 3.5), 1e-5, 1e5);
}
function mainSequenceLuminosity(b) {
  return mainSequenceLuminosityFromMass(Math.max(0.05, evoFinite(b.evolution && b.evolution.initialMass, b.mass) / M_UNIT));
}
function mainSequenceRadius(b) {
  const m = Math.max(0.08, evoFinite(b.evolution && b.evolution.initialMass, b.mass) / M_UNIT);
  return evoClamp(7 * Math.pow(m, 0.8), 1.2, 90);
}
function baselineRadius(b) {
  const r = evoFinite(b.evolution && b.evolution.initialRadius, 0);
  return r > 0 ? evoClamp(r, EVOLUTION_CONFIG.minRadius, EVOLUTION_CONFIG.maxRadius) : mainSequenceRadius(b);
}
function baselineLuminosity(b) {
  const l = evoFinite(b.evolution && b.evolution.initialLuminosity, 0);
  return l > 0 ? evoClamp(l, EVOLUTION_CONFIG.minLuminosity, EVOLUTION_CONFIG.maxLuminosity)
    : mainSequenceLuminosity(b);
}
function baselineTemperature(b) {
  const t = evoFinite(b.evolution && b.evolution.initialTemperature, 0);
  return t > 0 ? evoClamp(t, EVOLUTION_CONFIG.minTemp, EVOLUTION_CONFIG.maxTemp) : 5772;
}
function mainSequenceYears(b) {
  const m = Math.max(0.05, evoFinite(b.evolution && b.evolution.initialMass, b.mass) / M_UNIT);
  const years = EVOLUTION_CONFIG.lifetimeKYears * m / mainSequenceLuminosityFromMass(m);
  return evoClamp(years, 3e6, 1e11);
}
function supernovaCoreMass(b) {
  const initial = b.evolution && b.evolution.initialMass ? b.evolution.initialMass : b.mass;
  const m = Math.max(0.05, initial / M_UNIT);
  const low = EVOLVE.mainSeqMax / M_UNIT;    // 8 M☉
  const high = EVOLVE.massiveMax / M_UNIT;   // 20 M☉
  if (m >= high) return EVOLVE.tovLimit * 1.15;
  if (m >= low) {
    const t = (m - low) / Math.max(1e-9, high - low);
    return lerp(EVOLVE.wdLimit * 1.05, EVOLVE.tovLimit * 0.95, evoClamp(t, 0, 1));
  }
  return Math.max(EVOLUTION_CONFIG.minMass, initial * 0.18);
}
function stageRatio(b) {
  const evo = b.evolution;
  const stage = EVOLUTION_STAGES[evo && evo.stage];
  if (!stage) return 1;
  return evoClamp(evo.stageAge / Math.max(1e-9, stage.duration(b)), 0, 1);
}
/* 大步长下限制单步吸积/成长，避免行星被瞬时演化喂成黑洞 */
function boundedGrowth(b, dt, fraction) {
  const stage = EVOLUTION_STAGES[b.evolution && b.evolution.stage];
  const dur = stage ? stage.duration(b) : 1;
  return evoClamp(dt / Math.max(1e-9, dur) * fraction, 0, 0.05);
}
function growMassToward(b, target, growth) {
  if (b.mass >= target || growth <= 0) return;
  setMassSafe(b, Math.min(target, b.mass * (1 + growth)));
}

/* ---------- 阶段定义：每个阶段都有 update / canExit / onEnter / onExit ---------- */
function makeStage(def) {
  return Object.assign({
    category: 'star',
    nextStage: '',
    duration: function () { return yearsToSim(1e7); },
    update: function () {},
    canExit: function () { return false; },
    onEnter: function () {},
    onExit: function () {},
    exitStage: function (b) { return this.nextStage; },
    reason: '阶段完成'
  }, def);
}

const EVOLUTION_STAGES = {};

EVOLUTION_STAGES.molecular_cloud = makeStage({
  category: 'cloud', nextStage: 'protostar', duration: () => yearsToSim(5e6),
  eventName: 'cloudCollapse', notice: null, silent: true,
  update: function (b, dt, ctx) {
    const p = stageRatio(b);
    setRadiusSafe(b, Math.max(12, 42 * Math.cbrt(Math.max(b.mass, 0.1)) * (1 - 0.72 * p)));
    setCoreTemp(b, 10 + EVOLUTION_CONFIG.protoIgnition * 1.1 * p);
    setSurface(b, 10 + 2400 * p);
    setLuminosity(b, 1e-4 + 0.02 * p);
    if (ctx.shockwave || b.evolution.spin > 0.6) b.evolution.flags.protoplanetaryDisk = true;
  },
  canExit: function (b, dt, ctx) {
    return b.mass < EVOLVE.brownMin || b.evolution.coreTemp >= EVOLUTION_CONFIG.protoIgnition || ctx.shockwave;
  },
  exitStage: function (b) { return b.mass < EVOLVE.brownMin ? 'dissipated' : 'protostar'; },
  onEnter: function (b) { setSurface(b, 25); setLuminosity(b, 1e-4); },
  onExit: function () {}
});

EVOLUTION_STAGES.dissipated = makeStage({
  category: 'cloud', duration: () => yearsToSim(1e12), silent: true,
  update: function (b, dt) { setSurface(b, Math.max(3, b.temperature - dt * 0.01)); },
  canExit: function () { return false; },
  onEnter: function (b) { setLuminosity(b, 1e-8); },
  onExit: function () {}
});

EVOLUTION_STAGES.protostar = makeStage({
  category: 'star', nextStage: 'main_sequence', duration: () => yearsToSim(2e7),
  eventName: 'stellarBirth', notice: null,
  update: function (b, dt, ctx) {
    const p = stageRatio(b);
    const target = mainSequenceRadius(b) * 2.2;
    setRadiusSafe(b, Math.max(target, b.radius - dt * Math.max(0.05, b.radius * 0.08)));
    setCoreTemp(b, 1e5 + EVOLUTION_CONFIG.hIgnition * 1.05 * p);
    setSurface(b, 2600 + 3200 * p);
    setLuminosity(b, Math.max(0.05, mainSequenceLuminosity(b) * 3 * (1 - 0.6 * p)));
    setFuel(b, { h: 1 });
    if (ctx.accretionRate > 0) {
      growMassToward(b, EVOLVE.mainSeqMax * 2, Math.min(0.05, ctx.accretionRate * dt * 0.05));
    }
    if (ctx.tidalStrength > 0.01 || b.evolution.spin > 0.55) b.evolution.flags.protoplanetaryDisk = true;
  },
  canExit: function (b) {
    return b.evolution.coreTemp >= EVOLUTION_CONFIG.hIgnition && b.evolution.fuel.h > 0.2;
  },
  onEnter: function (b) {
    world.evolutionStats.births++;
    setFuel(b, { h: 1 });
    setCoreTemp(b, 1e5);
    pushEvolutionEvent({
      time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'star',
      eventName: 'ignition', reason: '云核坍缩完成',
      notice: '✦ ' + b.name + ' 诞生为原恒星', toast: false
    });
  },
  onExit: function () {}
});

EVOLUTION_STAGES.main_sequence = makeStage({
  category: 'star', nextStage: 'subgiant',
  duration: function (b) { return yearsToSim(mainSequenceYears(b)); },
  eventName: 'mainSequence', notice: null, silent: true,
  update: function (b, dt) {
    const evo = b.evolution;
    const p = stageRatio(b);
    const burn = evoClamp(dt / Math.max(1e-9, this.duration(b)), 0, 0.6);
    setFuel(b, {
      h: Math.max(0, evo.fuel.h - burn),
      he: Math.min(1, evo.fuel.he + burn * 0.75)
    });
    evo.structure.coreFraction = evoClamp(evo.structure.coreFraction + burn * 0.8, 0, 1);
    evo.structure.coreMass = evo.structure.coreFraction * b.mass;
    /* 预设太阳等初始天体围绕自己的原始读数缓慢演化，不被“标准恒星”覆盖 */
    setRadiusSafe(b, baselineRadius(b) * (1 + 0.35 * p));
    setSurface(b, baselineTemperature(b) * (1 + 0.05 * p));
    setLuminosity(b, baselineLuminosity(b) * (1 + 0.6 * p));
    setCoreTemp(b, EVOLUTION_CONFIG.hIgnition * (1 + 0.7 * p));
  },
  canExit: function (b) { return b.evolution.fuel.h <= 0.12 || stageRatio(b) >= 1; },
  onEnter: function (b) {
    setFuel(b, { h: 1 });
    setCoreTemp(b, EVOLUTION_CONFIG.hIgnition);
    b.evolution.structure.degenerate = false;
    /* 从原恒星真正进入主序时才重建基线并着色 */
    b.evolution.initialRadius = mainSequenceRadius(b);
    b.evolution.initialLuminosity = mainSequenceLuminosity(b);
    b.evolution.initialTemperature = 5772 * Math.pow(Math.max(0.1, b.evolution.initialLuminosity), 0.12);
    setSurface(b, b.evolution.initialTemperature, true);
  },
  onExit: function (b) {
    pushEvolutionEvent({
      time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'star',
      fromStage: 'main_sequence', toStage: 'subgiant', eventName: 'hydrogenExhausted',
      reason: '核心氢耗尽', payload: { fuelH: b.evolution.fuel.h }
    });
  }
});

EVOLUTION_STAGES.subgiant = makeStage({
  category: 'star', nextStage: 'red_giant',
  duration: expansionDuration,
  eventName: 'subgiant', notice: null, silent: true,
  update: function (b) {
    const p = stageRatio(b);
    setRadiusSafe(b, baselineRadius(b) * (1 + 3.2 * p));
    setLuminosity(b, baselineLuminosity(b) * (1 + 5 * p));
    setSurface(b, baselineTemperature(b) * 0.9 - 1400 * p);
    setCoreTemp(b, EVOLUTION_CONFIG.hIgnition * (2 + 3 * p));
    b.evolution.structure.coreFraction = evoClamp(0.4 + 0.45 * p, 0, 1);
  },
  canExit: function (b, dt, ctx) {
    return massSolar(b) >= 8 || stageRatio(b) >= 1 || ctx.radiationFlux < 0;
  },
  exitStage: function (b) { return massSolar(b) >= 8 ? 'red_supergiant' : 'red_giant'; },
  onEnter: function (b) {
    setFuel(b, { h: 0.1, he: 0.6 });
    setSurface(b, baselineTemperature(b) * 0.9, true);
  },
  onExit: function () {}
});

EVOLUTION_STAGES.red_giant = makeStage({
  category: 'star', nextStage: 'helium_burning_giant',
  duration: expansionDuration,
  eventName: 'redGiant', notice: null,
  update: function (b, dt) {
    const evo = b.evolution;
    const p = stageRatio(b);
    const oldMass = b.mass;
    setRadiusSafe(b, baselineRadius(b) * (4 + 26 * p));
    setSurface(b, 3600 - 400 * p);
    setLuminosity(b, Math.min(3000, baselineLuminosity(b) * (8 + 60 * p)));
    setCoreTemp(b, EVOLUTION_CONFIG.heIgnition * p);
    setMassSafe(b, Math.max(EVOLVE.wdLimit * 0.4, evo.initialMass * (1 - 0.3 * p)));
    emitContinuousEjecta(b, Math.max(0, oldMass - b.mass), dt, '#ff9a6a');
    const inner = hasInnerBodies(b);
    if (inner) b.evolution.flags.engulfsInnerBodies = true;
  },
  canExit: function (b) { return b.evolution.coreTemp >= EVOLUTION_CONFIG.heIgnition || stageRatio(b) >= 1; },
  onEnter: function (b) {
    setSurface(b, 3600, true);
    if (hasInnerBodies(b)) {
      b.evolution.flags.engulfsInnerBodies = true;
      pushEvolutionEvent({
        time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'star',
        eventName: 'engulfsInnerBodies', reason: '内侧天体进入膨胀包层，吞噬交由现有碰撞系统处理',
        payload: { markerOnly: true }
      });
    }
  },
  onExit: function () {}
});

EVOLUTION_STAGES.helium_burning_giant = makeStage({
  category: 'star', nextStage: 'asymptotic_giant',
  duration: expansionDuration,
  eventName: 'heliumBurning', notice: null, silent: true,
  update: function (b, dt) {
    const evo = b.evolution;
    const p = stageRatio(b);
    const oldMass = b.mass;
    const burn = evoClamp(p / Math.max(1e-9, this.duration(b) / yearsToSim(1)), 0, 1);
    setFuel(b, { he: Math.max(0, evo.fuel.he - burn), c: Math.min(1, evo.fuel.c + burn * 0.6) });
    setRadiusSafe(b, baselineRadius(b) * (18 + 12 * Math.sin(p * Math.PI * 6) ** 2 + 10 * p));
    setSurface(b, 4200 - 700 * p);
    setLuminosity(b, Math.min(5000, baselineLuminosity(b) * (60 + 90 * p)));
    setCoreTemp(b, EVOLUTION_CONFIG.heIgnition * (1.1 + 0.5 * p));
    evo.structure.shellBurning = true;
    setMassSafe(b, Math.max(EVOLVE.wdLimit * 0.4, evo.initialMass * (1 - 0.12 * p)));
    emitContinuousEjecta(b, Math.max(0, oldMass - b.mass), dt, '#ff9a6a');
  },
  canExit: function (b) { return b.evolution.fuel.he <= 0.08 || stageRatio(b) >= 1; },
  onEnter: function (b) {
    setFuel(b, { he: Math.max(0.5, b.evolution.fuel.he) });
    setSurface(b, 4200, true);
  },
  onExit: function () {}
});

EVOLUTION_STAGES.asymptotic_giant = makeStage({
  category: 'star', nextStage: 'white_dwarf',
  duration: expansionDuration,
  eventName: 'planetaryNebula', notice: null,
  update: function (b, dt) {
    const evo = b.evolution;
    const p = stageRatio(b);
    const oldMass = b.mass;
    const targetCore = Math.min(EVOLVE.wdLimit * 0.92, evo.initialMass * 0.45);
    evo.structure.coreMass = targetCore;
    evo.structure.shellBurning = true;
    setRadiusSafe(b, baselineRadius(b) * (28 + 22 * p));
    setSurface(b, 3300 - 300 * p);
    setLuminosity(b, Math.min(8000, baselineLuminosity(b) * (90 + 120 * p)));
    setMassSafe(b, Math.max(targetCore, evo.initialMass * (1 - 0.55 * p)));
    emitContinuousEjecta(b, Math.max(0, oldMass - b.mass), dt, '#ff9a6a');
  },
  canExit: function (b) { return b.mass <= b.evolution.structure.coreMass * 1.2 || stageRatio(b) >= 1; },
  onEnter: function (b) {
    b.evolution.flags.shellBurning = true;
    setSurface(b, 3300, true);
  },
  onExit: function (b) {
    /* 质量已在阶段内连续抛完，这里只做收尾闪光，不再一次性生成大批碎片 */
    spawnFlash(b.position.x, b.position.y, b.position.z, '#ff9a6a', '#ffd479', 8);
    pushEvolutionEvent({
      time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'star',
      fromStage: 'asymptotic_giant', toStage: 'white_dwarf', eventName: 'planetaryNebula',
      reason: '外层剥落，抛出行星状星云', payload: { markerOnly: false }
    });
  }
});

EVOLUTION_STAGES.red_supergiant = makeStage({
  category: 'star', nextStage: 'advanced_burning',
  duration: expansionDuration,
  eventName: 'redSupergiant', notice: null,
  update: function (b, dt) {
    const p = stageRatio(b);
    const oldMass = b.mass;
    setRadiusSafe(b, baselineRadius(b) * (30 + 80 * p));
    setSurface(b, 3500 - 500 * p);
    setLuminosity(b, Math.min(1e5, baselineLuminosity(b) * (100 + 300 * p)));
    setCoreTemp(b, EVOLUTION_CONFIG.heIgnition * (1 + 5 * p));
    setMassSafe(b, Math.max(EVOLVE.wdLimit, b.evolution.initialMass * (1 - 0.18 * p)));
    emitContinuousEjecta(b, Math.max(0, oldMass - b.mass), dt, '#ffb37a');
  },
  canExit: function (b) { return b.evolution.coreTemp >= EVOLUTION_CONFIG.advancedIgnition || stageRatio(b) >= 1; },
  onEnter: function (b) {
    pushEvolutionEvent({
      time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'star',
      eventName: 'supergiant', reason: '大质量恒星离开主序', payload: {}
    });
  },
  onExit: function () {}
});

EVOLUTION_STAGES.advanced_burning = makeStage({
  category: 'star', nextStage: 'iron_core', duration: advancedBurnDuration,
  eventName: 'advancedBurning', notice: null,
  update: function (b) {
    const evo = b.evolution;
    const st = evo.structure;
    st.burnIndex = evoClamp(evoFinite(st.burnIndex, 0), 0, ADVANCED_ELEMENTS.length);
    const elapsed = Math.max(0, evo.stageAge - evoFinite(st.burnStartedAt, 0));
    if (elapsed >= this.duration(b) && st.burnIndex < ADVANCED_ELEMENTS.length - 1) {
      st.burnIndex++;
      st.burnStartedAt = evo.stageAge;
      const el = ADVANCED_ELEMENTS[st.burnIndex];
      setFuel(b, Object.assign({}, fuelFromRatios(st.burnIndex), { iron: 0 }));
      pushEvolutionEvent({
        time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'star',
        eventName: 'shellBurning', reason: '分层燃烧进入 ' + elementLabel(el),
        payload: { element: el, index: st.burnIndex }
      });
    }
    st.shellBurning = true;
    const idx = st.burnIndex;
    const burn = evoClamp((this.duration(b) > 0 ? evoFinite(st.burnStartedAt, 0) + this.duration(b) : 1), 0, 1);
    setFuel(b, Object.assign({}, fuelFromRatios(idx), { iron: idx >= 5 ? 0.6 : 0 }));
    setRadiusSafe(b, baselineRadius(b) * (80 + idx * 18));
    setLuminosity(b, Math.min(2e5, baselineLuminosity(b) * (250 + idx * 150)));
    setCoreTemp(b, EVOLUTION_CONFIG.advancedIgnition * (1 + idx * 0.6));
    setSurface(b, 3200);
    void burn;
  },
  canExit: function (b) {
    return b.evolution.structure.burnIndex >= ADVANCED_ELEMENTS.length - 1 || stageRatio(b) >= 1;
  },
  onEnter: function (b) {
    b.evolution.structure.burnIndex = 0;
    b.evolution.structure.burnStartedAt = 0;
    setFuel(b, fuelFromRatios(0));
    setSurface(b, 3200, true);
  },
  onExit: function () {}
});

EVOLUTION_STAGES.iron_core = makeStage({
  category: 'star', nextStage: 'core_collapse', duration: () => yearsToSim(1e4),
  eventName: 'ironCore', notice: null,
  update: function (b) {
    const evo = b.evolution;
    const p = stageRatio(b);
    evo.structure.coreMass = Math.max(evo.structure.coreMass, EVOLVE.wdLimit * (0.6 + 0.55 * p));
    evo.structure.coreFraction = evoClamp(evo.structure.coreMass / Math.max(b.mass, 0.001), 0, 1);
    evo.structure.degenerate = true;
    setFuel(b, { h: 0, he: 0, c: 0, ne: 0, o: 0, si: 0, iron: 0.9 + 0.1 * p });
    setRadiusSafe(b, baselineRadius(b) * 3);
    setLuminosity(b, Math.min(5e5, baselineLuminosity(b) * 600));
    setCoreTemp(b, EVOLUTION_CONFIG.advancedIgnition * 6);
  },
  canExit: function (b) {
    return b.evolution.structure.coreMass >= EVOLVE.wdLimit * 0.98 || stageRatio(b) >= 1;
  },
  onEnter: function (b) { setSurface(b, 3200, true); },
  onExit: function () {}
});

EVOLUTION_STAGES.core_collapse = makeStage({
  category: 'star', nextStage: 'supernova', duration: () => yearsToSim(1),
  eventName: 'coreCollapse', notice: null, noticeType: 'event',
  update: function (b) {
    const p = stageRatio(b);
    setRadiusSafe(b, Math.max(EVOLUTION_CONFIG.minRadius, b.radius * (1 - 0.35 * p)));
    setLuminosity(b, Math.min(1e12, 1e4 * (1 + 20 * p)));
    setCoreTemp(b, EVOLUTION_CONFIG.maxTemp * 0.5);
  },
  canExit: function (b) { return stageRatio(b) >= 0.4; },
  onEnter: function (b) {
    pushEvolutionEvent({
      time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'star',
      eventName: 'coreCollapse', reason: '铁核超过钱德拉塞卡极限', notice: '✦ ' + b.name + ' 核心坍缩',
      noticeType: 'event', toast: false
    });
  },
  onExit: function () {}
});

EVOLUTION_STAGES.supernova = makeStage({
  category: 'star', nextStage: '', duration: () => yearsToSim(2e3),
  eventName: 'supernova', notice: null, noticeType: 'event', silent: true,
  update: function (b) {
    const p = stageRatio(b);
    setLuminosity(b, Math.max(0.01, 1e10 * Math.exp(-6 * p)));
    setSurface(b, Math.max(3000, 1e6 * Math.exp(-5 * p)));
    /* 超新星抛层用粒子表现，不再把残骸半径撑到 5000 */
  },
  canExit: function (b) { return stageRatio(b) >= 1; },
  exitStage: function (b) { return fallbackStageFor(b); },
  onEnter: function (b) {
    /* 残骸按抛射后核心质量判定；核心质量由现有分档边界插值，不另建阈值表 */
    const coreMass = supernovaCoreMass(b);
    const remnant = remnantFor({ mass: coreMass });
    supernova(b, remnant);
    setMassSafe(b, coreMass);
    world.evolutionStats.supernovae++;
    b.evolution.flags.shockwave = true;
    b.evolution.flags.remnant = remnant;
    pushEvolutionEvent({
      time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'star',
      fromStage: 'core_collapse', toStage: 'supernova', eventName: 'supernova',
      reason: '核心坍缩抛射外层', notice: '✦ ' + b.name + ' 超新星爆发 → ' + TYPE_LOOK[remnant].label,
      noticeType: 'event', toast: false,
      payload: { x: b.position.x, y: b.position.y, z: b.position.z, shockwave: true, remnant: remnant }
    });
  },
  onExit: function () {}
});

EVOLUTION_STAGES.white_dwarf = makeStage({
  category: 'compact', duration: () => yearsToSim(1e10),
  eventName: 'whiteDwarf', notice: null,
  update: function (b, dt, ctx) {
    const evo = b.evolution;
    const dur = this.duration(b);
    const cooling = Math.exp(-dt / dur * 4);
    evo.structure.degenerate = true;
    evo.structure.shellBurning = false;
    setSurface(b, Math.max(3000, evo.surfTemp * cooling), false);
    setLuminosity(b, Math.max(1e-5, evo.luminosity * cooling));
    const wdR = clamp(Math.cbrt(b.mass / ((4 / 3) * Math.PI * EVOLVE.wdDensity)),
      0.15, Math.max(0.15, baselineRadius(b) * 0.2));
    setRadiusSafe(b, wdR);
    if (ctx.accretionRate > 0) {
      const growth = Math.min(0.05, ctx.accretionRate * dt * 0.02);
      setMassSafe(b, b.mass * (1 + growth));
      setSurface(b, evo.surfTemp * (1 + 0.001 * dt), false);
    }
    if (b.mass >= EVOLVE.wdLimit && !evo.flags.thermonuclearRunawayWarned) {
      evo.flags.thermonuclearRunawayWarned = true;
      pushEvolutionEvent({
        time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'compact',
        eventName: 'thermonuclearRunaway', reason: '吸积超过钱德拉塞卡极限；Ia 型超新星默认仅告警',
        notice: '⚠ ' + b.name + ' 达到 Ia 型超新星临界质量', noticeType: 'event', toast: false,
        payload: { defaultAction: 'warningOnly' }
      });
    }
  },
  canExit: function (b) { return b.mass >= EVOLVE.tovLimit; },
  exitStage: function () { return 'black_hole'; },
  onEnter: function (b) {
    world.evolutionStats.remnants++;
    setSurface(b, 30000, false);
    setLuminosity(b, 0.02);
    b.color = '#eaf4ff';
    b.evolution.structure.degenerate = true;
  },
  onExit: function (b) {
    pushEvolutionEvent({
      time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'compact',
      eventName: 'collapseToBlackHole', reason: '超过 TOV 极限', notice: '✦ ' + b.name + ' 坍缩为黑洞',
      noticeType: 'event', toast: false, payload: {}
    });
  }
});

EVOLUTION_STAGES.neutron_star = makeStage({
  category: 'compact', duration: () => yearsToSim(1e8),
  eventName: 'neutronStar', notice: null,
  update: function (b, dt, ctx) {
    const evo = b.evolution;
    const dur = this.duration(b);
    evo.spin *= Math.exp(-dt / dur * 2);
    evo.bField *= Math.exp(-dt / dur * 0.8);
    setSurface(b, Math.max(1000, evo.surfTemp * Math.exp(-dt / dur * 3)), false);
    setLuminosity(b, Math.max(1e-6, evo.luminosity * Math.exp(-dt / dur * 3)));
    if (ctx.accretionRate > 0) {
      const growth = Math.min(0.05, ctx.accretionRate * dt * 0.02);
      setMassSafe(b, b.mass * (1 + growth));
      setSurface(b, Math.min(1e7, evo.surfTemp * (1 + 0.002 * dt)), false);
    }
    if (evo.spin > 0.35 && evo.bField > 1e10 && !evo.flags.pulsarActive) {
      evo.flags.pulsarActive = true;
      pushEvolutionEvent({
        time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'compact',
        eventName: 'pulsarActive', reason: '强磁场 + 高自转', payload: {}
      });
    }
    if (evo.spin <= 0.15 && evo.flags.pulsarActive && !evo.flags.spinDown) {
      evo.flags.spinDown = true;
      evo.flags.pulsarActive = false;
      pushEvolutionEvent({
        time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'compact',
        eventName: 'spinDown', reason: '磁偶极辐射使自转减速', payload: {}
      });
    }
  },
  canExit: function (b) { return b.mass >= EVOLVE.tovLimit; },
  exitStage: function () { return 'black_hole'; },
  onEnter: function (b) {
    world.evolutionStats.remnants++;
    b.evolution.spin = 0.92;
    b.evolution.bField = 1e12;
    setSurface(b, 6e5, false);
    setLuminosity(b, 0.2);
    b.color = '#cfe8ff';
  },
  onExit: function (b) {
    pushEvolutionEvent({
      time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'compact',
      eventName: 'collapseToBlackHole', reason: '超过 TOV 极限', notice: '✦ ' + b.name + ' 坍缩为黑洞',
      noticeType: 'event', toast: false, payload: {}
    });
  }
});

EVOLUTION_STAGES.black_hole = makeStage({
  category: 'compact', duration: () => yearsToSim(1e13),
  eventName: 'blackHole', notice: null, silent: true,
  update: function (b, dt, ctx) {
    const evo = b.evolution;
    /* 相对论量只读：透镜 / 喷流 / 视界状态直接沿用引擎读数 */
    const correction = ctx.relativisticCorrection || {};
    evo.flags.lensing = !!correction.lensing;
    evo.flags.relativisticJet = !!correction.jets;
    evo.accretionRate = ctx.accretionRate;
    evo.accretionComposition = ctx.accretionComposition;
    if (ctx.accretionRate > 0) {
      const growth = Math.min(0.05, ctx.accretionRate * dt * 0.05);
      setMassSafe(b, b.mass * (1 + growth));
      evo.spin = evoClamp(evo.spin + Math.min(0.05, ctx.accretionRate * dt * 0.02), 0, 1);
      if (!evo.flags.accretion) {
        evo.flags.accretion = true;
        pushEvolutionEvent({
          time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'compact',
          eventName: 'accretion', reason: '吸积盘供能', payload: {}
        });
      }
      if (correction.jets && !evo.flags.jetEvent) {
        evo.flags.jetEvent = true;
        pushEvolutionEvent({
          time: world.simTime, bodyId: b.id, bodyName: b.name, category: 'compact',
          eventName: 'relativisticJet', reason: '吸积盘沿自转轴喷流', payload: {}
        });
      }
    }
    if (evo.flags.hawkingEnabled && evo.totalAge > yearsToSim(1e12)) {
      setMassSafe(b, Math.max(EVOLUTION_CONFIG.minMass, b.mass * Math.exp(-dt / this.duration(b))));
    }
    setLuminosity(b, Math.max(0, ctx.accretionRate * 1e6));
  },
  canExit: function () { return false; },
  onEnter: function (b) {
    world.evolutionStats.remnants++;
    b.evolution.structure.degenerate = true;
    setLuminosity(b, 0);
  },
  onExit: function () {}
});

EVOLUTION_STAGES.brown_dwarf = makeStage({
  category: 'star', nextStage: 'protostar', duration: () => yearsToSim(1e10),
  eventName: 'brownDwarf', notice: null, silent: true,
  update: function (b, dt) {
    const p = stageRatio(b);
    setRadiusSafe(b, mainSequenceRadius(b) * 0.9 * (1 - 0.2 * p));
    setSurface(b, Math.max(300, 2500 * Math.exp(-p * 2)));
    setLuminosity(b, Math.max(1e-5, 0.01 * Math.exp(-p * 3)));
    setCoreTemp(b, 1e5 * (1 + 0.2 * p));
  },
  canExit: function (b) { return b.mass >= EVOLVE.brownMax; },
  onEnter: function (b) { setFuel(b, { h: 1 }); },
  onExit: function () {}
});

/* ---------- 行星 / 卫星 / 小天体链（低优先级，但保持同一状态机接口） ---------- */
EVOLUTION_STAGES.protoplanetary_disk = makeStage({
  category: 'cloud', nextStage: 'planetesimals', duration: () => yearsToSim(2e6), silent: true,
  update: function (b) {
    const p = stageRatio(b);
    setRadiusSafe(b, Math.max(4, 30 * (1 - 0.8 * p)));
    setSurface(b, 300 + 900 * p);
    setLuminosity(b, 1e-4);
    b.evolution.flags.protoplanetaryDisk = true;
  },
  canExit: function (b) { return stageRatio(b) >= 1; },
  onEnter: function (b) { b.evolution.flags.protoplanetaryDisk = true; },
  onExit: function () {}
});

EVOLUTION_STAGES.planetesimals = makeStage({
  category: 'asteroid', nextStage: 'protoplanet', duration: () => yearsToSim(1e7), silent: true,
  update: function (b, dt, ctx) {
    growMassToward(b, EVOLVE.brownMin * 0.02,
      Math.min(0.05, ctx.accretionRate * dt * 0.01 + boundedGrowth(b, dt, 0.2)));
    setSurface(b, 500 + 800 * stageRatio(b));
  },
  canExit: function (b) { return b.mass >= EVOLVE.brownMin * 0.02 || stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.protoplanet = makeStage({
  category: 'planet', nextStage: 'planet', duration: () => yearsToSim(2e7), silent: true,
  update: function (b, dt, ctx) {
    const p = stageRatio(b);
    growMassToward(b, EVOLVE.brownMin,
      Math.min(0.05, ctx.accretionRate * dt * 0.02 + boundedGrowth(b, dt, 0.25)));
    setRadiusSafe(b, baselineRadius(b) * 0.25 * (0.4 + 0.8 * p));
    setSurface(b, 700 + 900 * p);
    b.evolution.structure.coreFraction = evoClamp(p * 0.6, 0, 1);
  },
  canExit: function (b) { return b.mass >= EVOLVE.brownMin || stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.planet = makeStage({
  category: 'planet', duration: () => yearsToSim(1e9), silent: true,
  update: function (b, dt, ctx) {
    setSurface(b, 288 + ctx.radiationFlux * 40, false);
    if (b.evolution.flags.tidalHeating > 0.4) setSurface(b, b.temperature + ctx.tidalHeating * 30, false);
  },
  canExit: function (b, dt, ctx) { return stageRatio(b) > 0.01 || ctx.radiationFlux > 0; },
  exitStage: function (b, ctx) {
    if (b.mass > EVOLVE.brownMin * 0.5) return 'gas_protoplanet';
    if (ctx.stellarDistance < 60 && ctx.radiationFlux > 8) return 'molten_surface';
    if (ctx.stellarDistance > 220 || ctx.radiationFlux < 0.2) return 'icy_body';
    return 'crust_formation';
  },
  onEnter: function () {}, onExit: function () {}
});

function rockyYears(b, base) {
  return yearsToSim(base * Math.pow(Math.max(0.05, massSolar(b) / 0.001), 0.25));
}

EVOLUTION_STAGES.molten_surface = makeStage({
  category: 'planet', nextStage: 'crust_formation', duration: b => rockyYears(b, 7e7), silent: true,
  update: function (b, dt, ctx) {
    setSurface(b, 1400 * (1 - 0.5 * stageRatio(b)) + ctx.tidalHeating * 200, false);
    setLuminosity(b, 0.002 * (1 - stageRatio(b)));
  },
  canExit: function (b) { return stageRatio(b) >= 1; },
  onEnter: function (b) { b.evolution.flags.moltenSurface = true; },
  onExit: function () {}
});

EVOLUTION_STAGES.crust_formation = makeStage({
  category: 'planet', nextStage: 'geologically_active', duration: b => rockyYears(b, 2e8), silent: true,
  update: function (b) { setSurface(b, 320 - 120 * stageRatio(b), false); },
  canExit: function (b) { return stageRatio(b) >= 1; },
  onEnter: function (b) { b.evolution.flags.moltenSurface = false; },
  onExit: function () {}
});

EVOLUTION_STAGES.geologically_active = makeStage({
  category: 'planet', nextStage: 'cooling', duration: b => rockyYears(b, 3e9) * 2, silent: true,
  update: function (b, dt, ctx) {
    b.evolution.flags.tidalHeating = ctx.tidalHeating;
    setSurface(b, 260 + ctx.tidalHeating * 120, false);
  },
  canExit: function (b) { return stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.cooling = makeStage({
  category: 'planet', nextStage: 'dead', duration: b => rockyYears(b, 6e9) * 3, silent: true,
  update: function (b, dt, ctx) {
    const activeBoost = 1 + ctx.tidalHeating * 4;
    setSurface(b, Math.max(90, 250 * Math.exp(-stageRatio(b) * 2 / activeBoost)), false);
  },
  canExit: function (b) { return stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.dead = makeStage({
  category: 'planet', duration: () => yearsToSim(1e12), silent: true,
  update: function (b) { setSurface(b, Math.max(3, b.temperature * 0.9999), false); },
  canExit: function () { return false; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.gas_protoplanet = makeStage({
  category: 'planet', nextStage: 'gas_giant', duration: () => yearsToSim(8e6), silent: true,
  update: function (b, dt, ctx) {
    growMassToward(b, Math.max(b.mass, EVOLVE.brownMax),
      Math.min(0.05, ctx.accretionRate * dt * 0.03 + boundedGrowth(b, dt, 0.2)));
    setRadiusSafe(b, baselineRadius(b) * (1 + 0.2 * stageRatio(b)));
    setSurface(b, 900 + 500 * stageRatio(b), false);
  },
  canExit: function (b) { return stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.gas_giant = makeStage({
  category: 'planet', nextStage: 'cooling_gas_giant', duration: () => yearsToSim(5e8), silent: true,
  update: function (b) { setSurface(b, 700 - 350 * stageRatio(b), false); },
  canExit: function (b) { return stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.cooling_gas_giant = makeStage({
  category: 'planet', duration: () => yearsToSim(8e9), silent: true,
  update: function (b, dt, ctx) {
    setSurface(b, Math.max(60, 350 * Math.exp(-stageRatio(b) * 2) + ctx.radiationFlux * 5), false);
  },
  canExit: function () { return false; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.icy_body = makeStage({
  category: 'planet', nextStage: 'comet', duration: () => yearsToSim(1e8), silent: true,
  update: function (b) { setSurface(b, Math.max(50, 180 - 120 * stageRatio(b)), false); },
  canExit: function (b) { return stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.comet = makeStage({
  category: 'asteroid', nextStage: 'active_comet', duration: () => yearsToSim(5e8), silent: true,
  update: function (b, dt, ctx) {
    if (ctx.radiationFlux > 0.5) setSurface(b, Math.min(400, 80 + ctx.radiationFlux * 20), false);
  },
  canExit: function (b, dt, ctx) { return ctx.radiationFlux > 0.5 || stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.active_comet = makeStage({
  category: 'asteroid', nextStage: 'depleted_comet', duration: () => yearsToSim(2e7), silent: true,
  update: function (b, dt, ctx) {
    b.evolution.flags.coma = ctx.radiationFlux > 0.5;
    b.evolution.flags.tail = ctx.radiationFlux > 0.5;
    setMassSafe(b, Math.max(EVOLUTION_CONFIG.minMass, b.mass * (1 - dt / this.duration(b) * 0.05)));
    b.evolution.flags.perihelionCount = evoFinite(b.evolution.flags.perihelionCount, 0) + dt / this.duration(b);
  },
  canExit: function (b) { return evoFinite(b.evolution.flags.perihelionCount, 0) >= 3 || stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.depleted_comet = makeStage({
  category: 'asteroid', duration: () => yearsToSim(1e10), silent: true,
  update: function (b) {
    b.evolution.flags.coma = false;
    b.evolution.flags.tail = false;
    setSurface(b, 60, false);
  },
  canExit: function () { return false; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.asteroid = makeStage({
  category: 'asteroid', duration: () => yearsToSim(5e9), silent: true,
  update: function (b, dt, ctx) {
    setSurface(b, Math.max(3, b.temperature * (1 - dt / this.duration(b) * 0.01)), false);
    setMassSafe(b, Math.max(EVOLUTION_CONFIG.minMass, b.mass * (1 - dt / this.duration(b) * 0.002)));
    if (ctx.tidalStrength > 0.02 || b.tearing > 0) b.evolution.flags.fragmentationCandidate = true;
  },
  canExit: function () { return false; },
  onEnter: function () {}, onExit: function () {}
});

EVOLUTION_STAGES.moon = makeStage({
  category: 'moon', nextStage: 'cooling', duration: b => rockyYears(b, 4e9), silent: true,
  update: function (b, dt, ctx) {
    b.evolution.flags.tidalHeating = ctx.tidalHeating;
    setSurface(b, Math.max(30, 220 * Math.exp(-stageRatio(b)) + ctx.tidalHeating * 80), false);
  },
  canExit: function (b) { return stageRatio(b) >= 1; },
  onEnter: function () {}, onExit: function () {}
});

/* ---------- 阶段内辅助 ---------- */
function advancedBurnDuration(b) {
  const idx = evoClamp(evoFinite(b.evolution.structure.burnIndex, 0), 0, ADVANCED_ELEMENTS.length - 1);
  return yearsToSim(2e7 * ADVANCED_RATIO[idx]);
}
function fuelFromRatios(idx) {
  const f = { h: 0, he: 0, c: 0, ne: 0, o: 0, si: 0, iron: 0 };
  for (let i = 0; i < ADVANCED_ELEMENTS.length; i++) {
    f[ADVANCED_ELEMENTS[i]] = i >= idx ? 0 : ADVANCED_RATIO[i] / ADVANCED_RATIO[Math.max(0, idx - 1)];
  }
  f[ADVANCED_ELEMENTS[Math.min(idx, ADVANCED_ELEMENTS.length - 1)]] = 1;
  return f;
}
function elementLabel(el) {
  return ({ h: '氢', he: '氦', c: '碳', ne: '氖', o: '氧', si: '硅', iron: '铁' })[el] || el;
}
function hasInnerBodies(b) {
  for (let i = 0; i < world.bodies.length; i++) {
    const o = world.bodies[i];
    if (o === b || !o.alive || isStarLike(o) || isBH(o)) continue;
    if (b.position.distanceTo(o.position) < Math.max(18, b.radius * 24)) return true;
  }
  return false;
}

/* ---------- 模块主循环 ---------- */
function updateCelestialEvolution(simDt, dilationFactors) {
  evolutionFrameId++;
  if (!flags.evolution) return;
  const dt = evoClamp(evoFinite(simDt, 0), 0, EVOLUTION_CONFIG.maxDt);
  if (dt <= 0) return;
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    if (!b.alive) continue;
    const evo = b.evolution || (b.evolution = makeEvolutionState(b, {}));
    const tf = evoClamp(evoFinite(dilationFactors && dilationFactors[i], 1),
      EVOLUTION_CONFIG.minDilation, EVOLUTION_CONFIG.maxDilation);
    /* 演化时钟：直接继承 τ/t，不重复计算相对论 */
    const effectiveDt = dt * tf * evolveSpeed;
    sanitizeEvolutionState(b);
    evo.stageAge += effectiveDt;
    evo.totalAge += effectiveDt;
    let guard = 0;
    while (guard++ < EVOLUTION_CONFIG.maxTransitionsPerFrame) {
      let stage = EVOLUTION_STAGES[evo.stage];
      if (!stage) break;
      const ctx = getEvolutionContext(b, tf);
      stage.update(b, effectiveDt, ctx);
      applyRadiusContraction(b, effectiveDt);
      if (!stage.canExit(b, effectiveDt, ctx)) break;
      const next = stage.exitStage(b, ctx);
      if (!next || !EVOLUTION_STAGES[next]) break;
      if (!transitionStage(b, next, stage.reason, {})) break;
    }
    if (evolutionFrameId % 12 === 0) snapshotStable(b);
  }
}

/* ---------- UI / 存档辅助 ---------- */
function resetEvolutionRuntime() {
  world.evolutionStats.supernovae = 0;
  world.evolutionStats.births = 0;
  world.evolutionStats.remnants = 0;
  evolutionEvents.length = 0;
  evolutionEventKeys.clear();
  evolutionFrameId = 0;
}

function evolutionFuelPercent(b) {
  const fuel = b && b.evolution && b.evolution.fuel;
  if (!fuel) return { h: 0, total: 0 };
  let total = 0;
  for (let i = 0; i < FUEL_KEYS.length; i++) total += evoClamp(fuel[FUEL_KEYS[i]], 0, 1);
  return {
    h: evoClamp(fuel.h, 0, 1) * 100,
    total: evoClamp(total / FUEL_KEYS.length, 0, 1) * 100
  };
}

function evolutionEta(b) {
  const evo = b && b.evolution;
  if (!evo || !EVOLUTION_STAGES[evo.stage]) return { years: 0, simSeconds: 0 };
  const dur = EVOLUTION_STAGES[evo.stage].duration(b);
  const remainSim = Math.max(0, dur - evo.stageAge);
  const tf = evoClamp(timeFactor(b), EVOLUTION_CONFIG.minDilation, EVOLUTION_CONFIG.maxDilation);
  return {
    years: simToYears(remainSim),
    simSeconds: remainSim / Math.max(1e-9, tf * evolveSpeed)
  };
}

function formatEvolutionYears(years) {
  const y = Math.max(0, evoFinite(years, 0));
  if (y >= 1e12) return (y / 1e9).toFixed(2) + ' Gyr';
  if (y >= 1e9) return (y / 1e9).toFixed(2) + ' Gyr';
  if (y >= 1e6) return (y / 1e6).toFixed(2) + ' Myr';
  if (y >= 1e3) return (y / 1e3).toFixed(2) + ' kyr';
  return y.toFixed(0) + ' yr';
}

function exportEvolutionState(evo, round) {
  const r = typeof round === 'function' ? round : (v => v);
  if (!evo) return null;
  const fuel = {};
  for (let i = 0; i < FUEL_KEYS.length; i++) fuel[FUEL_KEYS[i]] = r(evoFinite(evo.fuel[FUEL_KEYS[i]], 0));
  return {
    category: evo.category,
    stage: evo.stage,
    stageAge: r(evoFinite(evo.stageAge, 0)),
    totalAge: r(evoFinite(evo.totalAge, 0)),
    coreTemp: r(evoFinite(evo.coreTemp, 1)),
    surfTemp: r(evoFinite(evo.surfTemp, 1)),
    luminosity: r(evoFinite(evo.luminosity, 0.001)),
    fuel: fuel,
    structure: {
      coreMass: r(evoFinite(evo.structure.coreMass, 0)),
      coreFraction: r(evoFinite(evo.structure.coreFraction, 0)),
      shellBurning: !!evo.structure.shellBurning,
      degenerate: !!evo.structure.degenerate,
      burnIndex: evoFinite(evo.structure.burnIndex, 0),
      burnStartedAt: r(evoFinite(evo.structure.burnStartedAt, 0))
    },
    spin: r(evoFinite(evo.spin, 0)),
    bField: r(evoFinite(evo.bField, 0)),
    nextStage: evo.nextStage || '',
    flags: Object.assign({}, evo.flags || {}),
    contraction: evo.contraction ? {
      active: !!evo.contraction.active,
      from: r(evoFinite(evo.contraction.from, 0)),
      target: r(evoFinite(evo.contraction.target, 0)),
      elapsed: r(evoFinite(evo.contraction.elapsed, 0)),
      duration: r(evoFinite(evo.contraction.duration, 0))
    } : null,
    history: (evo.history || []).slice(-12),
    warnings: (evo.warnings || []).slice(-4),
    stableFallback: !!evo.stableFallback,
    initialMass: r(evoFinite(evo.initialMass, 0)),
    initialRadius: r(evoFinite(evo.initialRadius, 0)),
    initialTemperature: r(evoFinite(evo.initialTemperature, 0)),
    initialLuminosity: r(evoFinite(evo.initialLuminosity, 0)),
    initialColor: typeof evo.initialColor === 'string' ? evo.initialColor : '',
    accretionRate: r(evoFinite(evo.accretionRate, 0)),
    accretionComposition: evo.accretionComposition || 'h'
  };
}

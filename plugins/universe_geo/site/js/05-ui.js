'use strict';

/* ================= SECTION: interaction ================= */
const pointers = new Map();
let rotateDrag = false;
let panDrag = false;
let movedDist = 0;
let pinch = null;
let downPos = { x: 0, y: 0 };

canvas.addEventListener('contextmenu', e => e.preventDefault());

canvas.addEventListener('pointerdown', e => {
  e.preventDefault();
  canvas.setPointerCapture && canvas.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

  if (pointers.size === 1) {
    downPos = { x: e.clientX, y: e.clientY };
    movedDist = 0;
    if (spawnMode) {
      beginSpawn(e.clientX, e.clientY);
      return;
    }
    rotateDrag = true;
    panDrag = (e.button === 2 || e.button === 1 || e.shiftKey);
    canvas.classList.add('grabbing');
  } else if (pointers.size === 2) {
    rotateDrag = false;
    panDrag = false;
    spawnDrag = null;
    const arr = Array.from(pointers.values());
    pinch = {
      d: Math.hypot(arr[0].x - arr[1].x, arr[0].y - arr[1].y),
      cx: (arr[0].x + arr[1].x) / 2,
      cy: (arr[0].y + arr[1].y) / 2
    };
  }
});

canvas.addEventListener('pointermove', e => {
  if (!pointers.has(e.pointerId)) return;
  const prev = pointers.get(e.pointerId);
  const cur = { x: e.clientX, y: e.clientY };
  pointers.set(e.pointerId, cur);
  const dx = cur.x - prev.x;
  const dy = cur.y - prev.y;

  if (spawnDrag) {
    updateSpawn(cur.x, cur.y);
    movedDist += Math.abs(dx) + Math.abs(dy);
    return;
  }
  if (pointers.size >= 2 && pinch) {
    const arr = Array.from(pointers.values());
    const d = Math.hypot(arr[0].x - arr[1].x, arr[0].y - arr[1].y);
    const cx = (arr[0].x + arr[1].x) / 2;
    const cy = (arr[0].y + arr[1].y) / 2;
    if (pinch.d > 0) {
      camera.dist = clamp(camera.dist * (pinch.d / Math.max(d, 1)), 30, 5000);
    }
    camera.target.addScaled(camera.right, -(cx - pinch.cx) * camera.dist * 0.0016);
    camera.target.addScaled(camera.up, (cy - pinch.cy) * camera.dist * 0.0016);
    pinch = { d: d, cx: cx, cy: cy };
    movedDist += 20;
    return;
  }
  if (rotateDrag) {
    movedDist += Math.abs(dx) + Math.abs(dy);
    if (panDrag) {
      const k = (2 * Math.tan(camera.fov / 2) * camera.dist) / H;
      camera.target.addScaled(camera.right, -dx * k);
      camera.target.addScaled(camera.up, dy * k);
      if (camera.follow) camera.follow = null;
    } else {
      camera.yaw += dx * 0.0055;
      camera.pitch = clamp(camera.pitch + dy * 0.0055, -1.45, 1.45);
    }
  }
});

function endPointer(e) {
  pointers.delete(e.pointerId);
  if (spawnDrag) {
    finishSpawn();
    return;
  }
  if (pointers.size === 0) {
    if (movedDist < 6 && rotateDrag && !panDrag) {
      pickAt(downPos.x, downPos.y);
    }
    rotateDrag = false;
    panDrag = false;
    pinch = null;
    canvas.classList.remove('grabbing');
  } else if (pointers.size === 1) {
    pinch = null;
    rotateDrag = true;
    panDrag = false;
    const rest = Array.from(pointers.values())[0];
    downPos = { x: rest.x, y: rest.y };
    movedDist = 10;
  }
}
canvas.addEventListener('pointerup', endPointer);
canvas.addEventListener('pointercancel', endPointer);

canvas.addEventListener('wheel', e => {
  e.preventDefault();
  const f = Math.exp(clamp(e.deltaY, -200, 200) * 0.0012);
  camera.dist = clamp(camera.dist * f, 30, 5000);
}, { passive: false });

canvas.addEventListener('dblclick', e => {
  const b = pickBodyAt(e.clientX, e.clientY);
  if (b) { selectBody(b); focusBody(b); }
});

function pickBodyAt(sx, sy) {
  const ray = screenRay(sx, sy);
  let best = null;
  let bestT = Infinity;
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    const z = camera.depthTo(b.position);
    if (z <= camera.near) continue;
    const tol = Math.max(b.radius * 1.5, z * 0.0065);
    const t = ray.intersectSphere(b.position, tol);
    if (t !== null && t < bestT) { bestT = t; best = b; }
  }
  metrics.raycasts++;
  return best;
}

function pickAt(sx, sy) {
  const b = pickBodyAt(sx, sy);
  if (b) selectBody(b);
  else {
    selected = null;
    camera.follow = null;
    predictPath = [];
    refreshInspector();
    refreshList();
  }
}

/* 投放 */
const SPRITE_PREVIEW = {
  asteroid: { mass: 3, radius: 0.7, color: '#9fb3c8', name: '小行星' },
  planet: { mass: 60, radius: 2.4, color: '#5fd6ff', name: '行星' },
  star: { mass: 5000, radius: 7, color: '#ffd479', name: '恒星' },
  blackhole: { mass: 20000, radius: 3, color: '#7b5cff', name: '黑洞' },
  neutronstar: { mass: 7000, radius: 1.2, color: '#cfe8ff', name: '中子星' },
  whitedwarf: { mass: 5000, radius: 1.8, color: '#eaf4ff', name: '白矮星' }
};

function beginSpawn(sx, sy) {
  const p = pointOnViewPlane(sx, sy);
  if (!p) return;
  spawnDrag = { start: p, current: p.clone(), sx: sx, sy: sy, path: [], bound: true };
  computeSpawnTrajectory();
}

function updateSpawn(sx, sy) {
  if (!spawnDrag) return;
  const p = pointOnViewPlane(sx, sy);
  if (!p) return;
  spawnDrag.current.copy(p);
  computeSpawnTrajectory();
}

function finishSpawn() {
  if (!spawnDrag) return;
  const s = spawnDrag;
  spawnDrag = null;
  const conf = SPRITE_PREVIEW[spawnKind];
  const v = s.current.clone().sub(s.start).mul(0.15);
  if (v.length() > 260) v.mul(260 / v.length());
  const b = addBody({
    name: conf.name + ' ' + (world.bodies.filter(x => x.name.indexOf(conf.name) === 0).length + 1),
    mass: conf.mass,
    radius: conf.radius,
    color: conf.color,
    type: spawnKind === 'star' ? 'star' : spawnKind === 'blackhole' ? 'bh'
      : (spawnKind === 'neutronstar' || spawnKind === 'whitedwarf') ? 'compact' : 'planet',
    glow: spawnKind === 'star' ? 0.85 : 0.45,
    position: s.start.clone(),
    velocity: v
  });
  b.trail.push(b.position.clone());
  computeAccelerations();
  selectBody(b);
  refreshList();
  toast('已投放：' + b.name + ' · 初速度 ' + v.length().toFixed(1));
  const autoEl = document.getElementById('autoRes');
  if (autoEl && autoEl.checked) {
    const pNum = clamp(parseInt(document.getElementById('resP').value, 10) || 2, 1, 9);
    const qNum = clamp(parseInt(document.getElementById('resQ').value, 10) || 1, 1, 9);
    applyResonance(b, pNum, qNum, null);
  }
  setSpawn(false);
}

/* ================= SECTION: selection & panels ================= */
function selectBody(b) {
  selected = b;
  if (b) {
    refreshInspector();
    updatePrediction();
    refreshList();
  }
}

function focusBody(b) {
  camera.follow = b;
  camera.dist = clamp(b.radius * 24, 90, 1400);
  toast('已锁定跟随 ' + b.name + ' · 再点「解除跟随」或按 Esc 退出');
  const panel = document.getElementById('rightPanel');
  if (window.innerWidth < 1024) panel.classList.add('open');
}

const EVOLUTION_EVENT_LABELS = {
  transition: '阶段变化', warning: '警告', stable_fallback: '安全兜底',
  ignition: '氢点火', stellarBirth: '恒星诞生', hydrogenExhausted: '氢耗尽',
  cloudCollapse: '云团坍缩', coreCollapse: '核心坍缩', supernova: '超新星',
  planetaryNebula: '行星状星云', thermonuclearRunaway: 'Ia 临界',
  pulsarActive: '脉冲星激活', spinDown: '自转减速', collapseToBlackHole: '坍缩',
  accretion: '吸积', relativisticJet: '相对论喷流',
  engulfsInnerBodies: '包层膨胀', shellBurning: '壳层燃烧', supergiant: '超巨星'
};

function formatCompactYears(years) {
  const y = Math.max(0, years);
  if (y >= 1e12) return (y / 1e12).toFixed(y >= 1e13 ? 0 : 1) + ' Tyr';
  if (y >= 1e9) return (y / 1e9).toFixed(y >= 1e10 ? 0 : 1) + ' Gyr';
  if (y >= 1e6) return (y / 1e6).toFixed(y >= 1e7 ? 0 : 1) + ' Myr';
  if (y >= 1e3) return (y / 1e3).toFixed(0) + ' kyr';
  return y.toFixed(0) + ' yr';
}

function formatEvolveLabel() {
  const perSim = EVOLUTION_CONFIG.yearsPerSimSecond * evolveSpeed;
  const head = evolveSpeed >= 1e6
    ? '瞬时 ' + evolveSpeed.toExponential(0) + '×'
    : (evolveSpeed >= 1000 ? fmtNum(evolveSpeed) : Number(evolveSpeed.toFixed(2))) + '×';
  return head + ' · ≈' + formatCompactYears(perSim) + '/s';
}

function refreshEvolutionInspector(b) {
  const evo = b && b.evolution;
  if (!evo) return;
  const fuel = evolutionFuelPercent(b);
  const eta = evolutionEta(b);
  document.getElementById('inspStage').textContent =
    stageLabel(evo.stage) + (evo.stableFallback ? ' · 兜底' : '');
  document.getElementById('inspStageAge').textContent = formatEvolutionYears(simToYears(evo.stageAge));
  document.getElementById('inspTotalAge').textContent = formatEvolutionYears(simToYears(evo.totalAge));
  document.getElementById('inspCoreTemp').textContent = fmtNum(evo.coreTemp) + ' K';
  document.getElementById('inspLuminosity').textContent = fmtNum(b.luminosity) + ' L☉';
  document.getElementById('inspFuel').textContent =
    fuel.h.toFixed(1) + '% / ' + fuel.total.toFixed(1) + '%';
  document.getElementById('inspNextStage').textContent =
    evo.nextStage ? stageLabel(evo.nextStage) : '终态';
  document.getElementById('inspEta').textContent =
    formatEvolutionYears(eta.years) + ' · ' + fmtNum(eta.simSeconds) + 's';
}

function refreshEvolutionLog() {
  const el = document.getElementById('evolutionLog');
  if (!el) return;
  el.textContent = '';
  const recent = evolutionEvents.slice(-5).reverse();
  for (let i = 0; i < recent.length; i++) {
    const ev = recent[i];
    const li = document.createElement('li');
    const time = document.createElement('time');
    time.textContent = ev.time.toFixed(1);
    const text = document.createElement('span');
    const label = EVOLUTION_EVENT_LABELS[ev.eventName] || ev.eventName;
    text.textContent = ' ' + ev.bodyName + ' · ' + label +
      (ev.toStage ? ' → ' + stageLabel(ev.toStage) : '');
    li.appendChild(time);
    li.appendChild(text);
    li.title = ev.reason || '';
    el.appendChild(li);
  }
}

function refreshInspector() {
  const empty = document.getElementById('inspEmpty');
  const box = document.getElementById('inspBody');
  const b = selected;
  if (!b || !b.alive) {
    empty.classList.remove('hidden');
    box.classList.add('hidden');
    selected = null;
    return;
  }
  empty.classList.add('hidden');
  box.classList.remove('hidden');
  document.getElementById('inspDot').style.background = b.color;
  document.getElementById('inspDot').style.color = b.color;
  document.getElementById('inspName').textContent = b.name;
  document.getElementById('inspType').textContent = (TYPE_LOOK[b.type] || TYPE_LOOK.planet).label;
  document.getElementById('inspMass').textContent = fmtNum(b.mass);
  document.getElementById('inspSolar').textContent = (b.mass / M_UNIT).toFixed(4) + ' M☉';
  document.getElementById('inspRadius').textContent = fmtNum(b.radius);
  document.getElementById('inspSpeed').textContent = b.velocity.length().toFixed(2);
  document.getElementById('inspDensity').textContent = fmtNum(b.density);
  document.getElementById('inspDist').textContent = b.position.length().toFixed(1);
  const beta = speedBeta(b), gamma = lorentzGamma(beta), tf = timeFactor(b);
  document.getElementById('inspBeta').textContent = beta.toFixed(4);
  document.getElementById('inspGamma').textContent = gamma.toFixed(3);
  document.getElementById('inspTau').textContent = tf.toFixed(6);
  const rs = schwarzschild(b.mass);
  document.getElementById('inspRs').textContent = fmtNum(rs);
  document.getElementById('inspCompact').textContent = (rs / Math.max(b.radius, 0.05)).toFixed(4);
  document.getElementById('inspProper').textContent = formatProperTime(b.properTime);
  refreshEvolutionInspector(b);
  const slider = document.getElementById('inspMassSlider');
  slider.value = clamp(Math.log10(Math.max(0.001, b.mass)), -3, 9);
  document.getElementById('btnFocus').textContent = camera.follow === b ? '解除跟随' : '聚焦';
  const dslider = document.getElementById('inspDensitySlider');
  dslider.value = clamp(Math.log10(Math.max(b.density, 1e-6)), -6, 12);

  const act = document.activeElement;
  const vxEl = document.getElementById('velX');
  const vyEl = document.getElementById('velY');
  const vzEl = document.getElementById('velZ');
  if (act !== vxEl) vxEl.value = b.velocity.x.toFixed(1);
  if (act !== vyEl) vyEl.value = b.velocity.y.toFixed(1);
  if (act !== vzEl) vzEl.value = b.velocity.z.toFixed(1);

  const refSel = document.getElementById('resRef');
  const keep = refSel.value;
  refSel.textContent = '';
  const oAuto = document.createElement('option');
  oAuto.value = 'auto';
  oAuto.textContent = '自动（最近轨道）';
  refSel.appendChild(oAuto);
  const cands = world.bodies
    .filter(x => x !== b && x.alive && x.mass >= 0.5)
    .sort((p1, p2) => p2.mass - p1.mass)
    .slice(0, 10);
  for (let i = 0; i < cands.length; i++) {
    const o = document.createElement('option');
    o.value = String(cands[i].id);
    o.textContent = cands[i].name + ' · ' + fmtNum(cands[i].mass);
    refSel.appendChild(o);
  }
  let keepOk = false;
  for (let i = 0; i < refSel.options.length; i++) {
    if (refSel.options[i].value === keep) keepOk = true;
  }
  refSel.value = keepOk ? keep : 'auto';
  drawRelChart();
}

function refreshList() {
  const el = document.getElementById('bodyList');
  const sorted = world.bodies.slice().sort((a, b) => b.mass - a.mass);
  const list = sorted.slice(0, 60);
  el.innerHTML = '';
  for (let i = 0; i < list.length; i++) {
    const b = list[i];
    const li = document.createElement('li');
    if (b === selected) li.className = 'sel';
    li.dataset.id = b.id;
    const dot = document.createElement('i');
    dot.style.background = b.color;
    dot.style.color = b.color;
    const nm = document.createElement('span');
    nm.textContent = b.name;
    const ms = document.createElement('em');
    ms.textContent = fmtNum(b.mass);
    const tag = document.createElement('em');
    tag.className = 'tag';
    tag.textContent = (TYPE_LOOK[b.type] || TYPE_LOOK.planet).label;
    li.appendChild(dot);
    li.appendChild(nm);
    li.appendChild(tag);
    li.appendChild(ms);
    li.addEventListener('click', () => { selectBody(b); });
    el.appendChild(li);
  }
  document.getElementById('bodyCount').textContent = world.bodies.length;
}

/* ================= SECTION: relativity chart ================= */
function drawRelChart() {
  const cv = document.getElementById('relChart');
  if (!cv) return;
  const rect = cv.getBoundingClientRect();
  if (rect.width < 4 || rect.height < 4) return;
  const cw = rect.width, ch = rect.height;
  if (cv.width !== Math.floor(cw * dpr) || cv.height !== Math.floor(ch * dpr)) {
    cv.width = Math.floor(cw * dpr);
    cv.height = Math.floor(ch * dpr);
  }
  const c = cv.getContext('2d');
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.fillStyle = 'rgba(4,8,18,.75)';
  c.fillRect(0, 0, cw, ch);
  const padL = 28, padR = 9, padT = 15, padB = 18;
  const gw = cw - padL - padR, gh = ch - padT - padB;
  const yMax = 6;
  const X = beta => padL + beta * gw;
  const Y = g => padT + gh - ((g - 1) / (yMax - 1)) * gh;
  c.strokeStyle = 'rgba(70,110,165,.22)';
  c.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const gx = padL + gw * i / 4;
    c.beginPath(); c.moveTo(gx, padT); c.lineTo(gx, padT + gh); c.stroke();
  }
  for (let i = 0; i <= 5; i++) {
    const gy = padT + gh * i / 5;
    c.beginPath(); c.moveTo(padL, gy); c.lineTo(padL + gw, gy); c.stroke();
  }
  c.beginPath();
  for (let i = 0; i <= 220; i++) {
    const beta = (i / 220) * 0.995;
    const px = X(beta), py = Y(Math.min(lorentzGamma(beta), yMax));
    if (i === 0) c.moveTo(px, py); else c.lineTo(px, py);
  }
  c.strokeStyle = '#4fc3f7';
  c.lineWidth = 1.7;
  c.stroke();
  c.fillStyle = '#58789c';
  c.font = '9px ui-monospace,monospace';
  c.textAlign = 'center';
  for (let i = 0; i <= 4; i++) c.fillText((i * 0.25).toFixed(2), padL + gw * i / 4, padT + gh + 12);
  c.textAlign = 'right';
  for (let i = 0; i <= 5; i++) c.fillText((yMax - (yMax - 1) * i / 5).toFixed(1), padL - 4, padT + gh * i / 5 + 3);
  c.textAlign = 'left';
  c.fillText('γ', 5, padT + 8);
  c.textAlign = 'right';
  c.fillText('β', padL + gw, padT + gh + 12);
  if (selected && selected.alive) {
    const beta = speedBeta(selected), gamma = lorentzGamma(beta);
    const px = X(beta), py = Y(Math.min(gamma, yMax));
    c.save();
    c.setLineDash([3, 4]);
    c.strokeStyle = 'rgba(255,255,255,.22)';
    c.beginPath();
    c.moveTo(padL, py); c.lineTo(px, py);
    c.moveTo(px, padT + gh); c.lineTo(px, py);
    c.stroke();
    c.restore();
    c.beginPath();
    c.arc(px, py, 4.5, 0, TAU);
    c.fillStyle = gamma > 2 ? '#ff5370' : gamma > 1.2 ? '#ffb74d' : '#7ee0a0';
    c.fill();
    c.strokeStyle = '#fff';
    c.lineWidth = 1;
    c.stroke();
    c.fillStyle = '#a8c8e8';
    c.font = '9px ui-monospace,monospace';
    c.textAlign = 'right';
    c.fillText('γ=' + gamma.toFixed(2) + '  β=' + beta.toFixed(3), padL + gw - 2, padT + 9);
  }
}

/* ================= SECTION: HUD ================= */
let fpsAccum = 0, fpsCount = 0, hudAccum = 0;

function refreshHUD() {
  let ke = 0, mass = 0, debris = 0;
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    const v = b.velocity;
    ke += 0.5 * b.mass * (v.x * v.x + v.y * v.y + v.z * v.z);
    mass += b.mass;
    if (b.type === 'debris') debris++;
  }
  document.getElementById('statBodies').textContent = world.bodies.length;
  document.getElementById('statDebris').textContent = debris;
  document.getElementById('statMass').textContent = fmtNum(mass);
  document.getElementById('statColl').textContent = world.collisions;
  document.getElementById('statKE').textContent = fmtNum(ke);
  document.getElementById('statTime').textContent = fmtNum(world.simTime);
  document.getElementById('statPairs').textContent = fmtNum(world.bodies.length * (world.bodies.length - 1) / 2);
  document.getElementById('statFPS').textContent = Math.round(fpsSmooth);
  document.getElementById('statSupernovae').textContent = world.evolutionStats.supernovae;
  document.getElementById('statBirths').textContent = world.evolutionStats.births;
  document.getElementById('statRemnants').textContent = world.evolutionStats.remnants;
  refreshEvolutionLog();

  const n = world.bodies.length;
  const pairs = n * (n - 1) / 2;
  document.getElementById('statVec').textContent = fmtCount(metrics.gravityPairs * 9 + metrics.transforms * 6);
  document.getElementById('statTransform').textContent = fmtCount(metrics.transforms);
  document.getElementById('statRigid').textContent = fmtCount(metrics.integrals);
  document.getElementById('statRay').textContent = fmtCount(metrics.raycasts);
  document.getElementById('statProj').textContent = fmtCount(metrics.projections);
  document.getElementById('statNB').textContent = fmtCount(metrics.nbodies);

  if (uiDirty) { uiDirty = false; refreshList(); }
  const focusBtn = document.getElementById('btnFocus');
  if (focusBtn && selected && selected.alive) {
    focusBtn.textContent = camera.follow === selected ? '解除跟随' : '聚焦';
  }
  if (selected && selected.alive) {
    document.getElementById('inspType').textContent = (TYPE_LOOK[selected.type] || TYPE_LOOK.planet).label;
    document.getElementById('inspMass').textContent = fmtNum(selected.mass);
    document.getElementById('inspSolar').textContent = (selected.mass / M_UNIT).toFixed(4) + ' M☉';
    document.getElementById('inspRadius').textContent = fmtNum(selected.radius);
    document.getElementById('inspSpeed').textContent = selected.velocity.length().toFixed(2);
    document.getElementById('inspDist').textContent = selected.position.length().toFixed(1);
    const beta = speedBeta(selected), tf = timeFactor(selected);
    document.getElementById('inspBeta').textContent = beta.toFixed(4);
    document.getElementById('inspGamma').textContent = lorentzGamma(beta).toFixed(3);
    document.getElementById('inspTau').textContent = tf.toFixed(6);
    const rsNow = schwarzschild(selected.mass);
    document.getElementById('inspRs').textContent = fmtNum(rsNow);
    document.getElementById('inspCompact').textContent = (rsNow / Math.max(selected.radius, 0.05)).toFixed(4);
    document.getElementById('inspProper').textContent = formatProperTime(selected.properTime);
    refreshEvolutionInspector(selected);
  }
  drawRelChart();
}

/* ================= SECTION: save & load ================= */
function exportUniverse() {
  try {
    const d = new Date();
    const pad = (n) => (n < 10 ? '0' + n : '' + n);
    const stamp = d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + '-' + pad(d.getHours()) + pad(d.getMinutes());
    const r3 = (v) => Math.round(v * 1000) / 1000;
    const data = {
      app: 'universe-sandbox',
      version: 2,
      savedAt: d.toISOString(),
      simTime: r3(world.simTime),
      collisions: world.collisions,
      preset: world.preset,
      speed: speed,
      evolveSpeed: evolveSpeed,
      evolutionStats: Object.assign({}, world.evolutionStats),
      flags: {
        trails: flags.trails, orbits: flags.orbits, labels: flags.labels,
        grid: flags.grid, fragments: flags.fragments, rings: flags.rings,
        lens: flags.lens, tidal: flags.tidal, reltime: flags.reltime,
        vectors: flags.vectors, evolution: flags.evolution
      },
      camera: {
        target: [r3(camera.target.x), r3(camera.target.y), r3(camera.target.z)],
        yaw: camera.yaw, pitch: camera.pitch, dist: camera.dist
      },
      bodies: []
    };
    for (let i = 0; i < world.bodies.length; i++) {
      const b = world.bodies[i];
      data.bodies.push({
        name: b.name, type: b.type, color: b.color, glow: b.glow,
        mass: r3(b.mass), density: r3(b.density), radius: r3(b.radius),
        position: [r3(b.position.x), r3(b.position.y), r3(b.position.z)],
        velocity: [r3(b.velocity.x), r3(b.velocity.y), r3(b.velocity.z)],
        properTime: r3(b.properTime),
        stellarAge: r3(b.stellarAge || 0),
        temperature: r3(b.temperature),
        luminosity: r3(b.luminosity),
        evolution: exportEvolutionState(b.evolution, r3)
      });
    }
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = '宇宙沙盘-' + stamp + '.json';
    if (document.body && document.body.appendChild) document.body.appendChild(a);
    a.click();
    if (document.body && document.body.removeChild) document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
    toast('已导出 ' + data.bodies.length + ' 个天体 · ' + a.download);
  } catch (err) {
    toast('导出失败：' + err.message);
  }
}

function syncControls() {
  const sr = document.getElementById('speedRange');
  if (sr) sr.value = speed;
  const sv = document.getElementById('speedVal');
  if (sv) sv.textContent = speed.toFixed(1) + '×';
  const er = document.getElementById('evolveRange');
  if (er) er.value = clamp(Math.log10(Math.max(1, evolveSpeed)), 0, 9);
  const ev = document.getElementById('evolveVal');
  if (ev) ev.textContent = formatEvolveLabel();
  document.querySelectorAll('[data-flag]').forEach(function (btn) {
    btn.classList.toggle('on', !!flags[btn.dataset.flag]);
  });
  document.querySelectorAll('.preset').forEach(function (el) {
    el.classList.toggle('on', el.dataset.key === world.preset);
  });
}

function importUniverseData(data) {
  if (!data || !Array.isArray(data.bodies) || !data.bodies.length) {
    toast('导入失败：存档中没有天体');
    return false;
  }
  const parsed = [];
  const list = data.bodies.slice(0, MAX_BODIES);
  for (let i = 0; i < list.length; i++) {
    const o = list[i];
    if (!o) continue;
    const pos = o.position || o.pos;
    const mass = Number(o.mass);
    if (!isFinite(mass) || mass <= 0 || !Array.isArray(pos) || pos.length < 3) continue;
    const px = Number(pos[0]), py = Number(pos[1]), pz = Number(pos[2]);
    if (!isFinite(px) || !isFinite(py) || !isFinite(pz)) continue;
    const vel = Array.isArray(o.velocity) ? o.velocity : (Array.isArray(o.vel) ? o.vel : [0, 0, 0]);
    const vx = Number(vel[0]) || 0, vy = Number(vel[1]) || 0, vz = Number(vel[2]) || 0;
    const rad = Number(o.radius);
    const den = Number(o.density);
    parsed.push({
      name: typeof o.name === 'string' && o.name ? o.name : '天体',
      type: typeof o.type === 'string' ? o.type : 'planet',
      color: typeof o.color === 'string' ? o.color : '#7fd8ff',
      glow: isFinite(Number(o.glow)) ? Number(o.glow) : 0.5,
      mass: mass,
      density: den > 0 ? den : (rad > 0 ? mass / ((4 / 3) * Math.PI * Math.pow(rad, 3)) : 1),
      radius: rad > 0 ? rad : undefined,
      position: new Vector3(px, py, pz),
      velocity: new Vector3(vx, vy, vz),
      properTime: isFinite(Number(o.properTime)) ? Number(o.properTime) : 0,
      stellarAge: isFinite(Number(o.stellarAge)) ? Number(o.stellarAge) : 0,
      temperature: isFinite(Number(o.temperature)) ? Number(o.temperature) : undefined,
      luminosity: isFinite(Number(o.luminosity)) ? Number(o.luminosity) : undefined,
      evolution: o.evolution && typeof o.evolution === 'object' ? o.evolution : null
    });
  }
  if (!parsed.length) {
    toast('导入失败：没有可用的天体数据');
    return false;
  }

  resetEvolutionRuntime();
  world.bodies = [];
  world.particles = [];
  world.simTime = isFinite(Number(data.simTime)) ? Number(data.simTime) : 0;
  world.collisions = isFinite(Number(data.collisions)) ? Number(data.collisions) : 0;
  world.preset = 'custom';
  pendingFragments.length = 0;
  selected = null;
  camera.follow = null;

  for (let i = 0; i < parsed.length; i++) {
    const o = parsed[i];
    const b = addBody({
      name: o.name, mass: o.mass, density: o.density, color: o.color,
      type: o.type, glow: o.glow, position: o.position, velocity: o.velocity,
      properTime: o.properTime, stellarAge: o.stellarAge,
      temperature: o.temperature, luminosity: o.luminosity, evolution: o.evolution
    });
    if (o.temperature !== undefined) b.evolution.surfTemp = o.temperature;
    if (o.luminosity !== undefined) b.evolution.luminosity = o.luminosity;
    const savedRadius = Number(o.radius);
    if (isFinite(savedRadius) && savedRadius > 0) {
      b.radius = clamp(savedRadius, EVOLUTION_CONFIG.minRadius, EVOLUTION_CONFIG.maxRadius);
      b.density = clamp(b.mass / ((4 / 3) * Math.PI * Math.pow(b.radius, 3)), 1e-6, EVOLUTION_CONFIG.maxDensity);
    }
    b.trail.push(b.position.clone());
  }

  if (data.camera) {
    const cm = data.camera;
    if (Array.isArray(cm.target) && cm.target.length >= 3) {
      const tx = Number(cm.target[0]), ty = Number(cm.target[1]), tz = Number(cm.target[2]);
      if (isFinite(tx) && isFinite(ty) && isFinite(tz)) camera.target.set(tx, ty, tz);
    }
    if (isFinite(Number(cm.yaw))) camera.yaw = Number(cm.yaw);
    if (isFinite(Number(cm.pitch))) camera.pitch = clamp(Number(cm.pitch), -1.45, 1.45);
    if (isFinite(Number(cm.dist))) camera.dist = clamp(Number(cm.dist), 30, 5000);
  }
  if (data.flags) {
    for (const k in flags) {
      if (typeof data.flags[k] === 'boolean') flags[k] = data.flags[k];
    }
  }
  if (isFinite(Number(data.speed))) speed = clamp(Number(data.speed), 0.1, 8);
  if (isFinite(Number(data.evolveSpeed))) {
    evolveSpeed = clamp(Number(data.evolveSpeed), 1, EVOLUTION_CONFIG.maxSpeed);
  }
  if (data.evolutionStats && typeof data.evolutionStats === 'object') {
    for (const k in world.evolutionStats) {
      const n = Number(data.evolutionStats[k]);
      world.evolutionStats[k] = Number.isFinite(n) ? Math.max(0, n) : 0;
    }
  }

  syncControls();
  computeAccelerations();
  updatePrediction();
  refreshInspector();
  refreshList();
  toast('已导入宇宙：' + world.bodies.length + ' 个天体');
  return true;
}

function importUniverseFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = function () {
    let data = null;
    try { data = JSON.parse(String(reader.result)); }
    catch (err) { toast('导入失败：不是有效的 JSON 文件'); return; }
    importUniverseData(data);
  };
  reader.onerror = function () { toast('导入失败：文件读取错误'); };
  reader.readAsText(file);
}

/* ================= SECTION: ui wiring ================= */
function toast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove('show'), 2200);
}

const presetGrid = document.getElementById('presetGrid');
PRESETS.forEach(p => {
  const btn = document.createElement('button');
  btn.className = 'preset';
  btn.dataset.key = p.key;
  const b = document.createElement('b');
  b.textContent = p.name;
  const em = document.createElement('em');
  em.textContent = p.desc;
  btn.appendChild(b);
  btn.appendChild(em);
  btn.addEventListener('click', () => loadPreset(p.key));
  presetGrid.appendChild(btn);
});

document.getElementById('btnExport').addEventListener('click', exportUniverse);
document.getElementById('btnImport').addEventListener('click', function () {
  const input = document.getElementById('importFile');
  if (input) input.click();
});
document.getElementById('importFile').addEventListener('change', function (e) {
  const f = e.target.files && e.target.files[0];
  importUniverseFile(f);
  e.target.value = '';
});

const spawnTypesEl = document.getElementById('spawnTypes');
['asteroid', 'planet', 'star', 'neutronstar', 'whitedwarf', 'blackhole'].forEach(k => {
  const conf = SPRITE_PREVIEW[k];
  const btn = document.createElement('button');
  btn.textContent = conf.name;
  btn.dataset.kind = k;
  if (k === spawnKind) btn.classList.add('on');
  btn.addEventListener('click', () => {
    spawnKind = k;
    document.querySelectorAll('#spawnTypes button').forEach(x => x.classList.toggle('on', x.dataset.kind === k));
  });
  spawnTypesEl.appendChild(btn);
});

const autoWrap = document.createElement('label');
autoWrap.className = 'auto-res';
const autoCb = document.createElement('input');
autoCb.type = 'checkbox';
autoCb.id = 'autoRes';
const autoTxt = document.createElement('span');
autoTxt.textContent = '投放后自动共振';
autoWrap.appendChild(autoCb);
autoWrap.appendChild(autoTxt);
spawnTypesEl.appendChild(autoWrap);

function setSpawn(on) {
  spawnMode = on;
  document.getElementById('btnSpawn').classList.toggle('on', on);
  spawnTypesEl.classList.toggle('hidden', !on);
  canvas.classList.toggle('spawning', on);
  if (!on) spawnDrag = null;
}

document.getElementById('btnSpawn').addEventListener('click', () => setSpawn(!spawnMode));
document.getElementById('btnPlay').addEventListener('click', togglePause);
document.getElementById('speedRange').addEventListener('input', e => {
  speed = parseFloat(e.target.value);
  document.getElementById('speedVal').textContent = speed.toFixed(1) + '×';
});
document.getElementById('evolveRange').addEventListener('input', e => {
  const power = clamp(parseFloat(e.target.value), 0, 9);
  evolveSpeed = clamp(Math.pow(10, power), 1, EVOLUTION_CONFIG.maxSpeed);
  document.getElementById('evolveVal').textContent = formatEvolveLabel();
});
document.getElementById('btnInstantEvolve').addEventListener('click', () => {
  const previous = evolveSpeed;
  const factors = [];
  for (let i = 0; i < world.bodies.length; i++) factors[i] = timeFactor(world.bodies[i]);
  try {
    evolveSpeed = EVOLUTION_CONFIG.maxSpeed;
    updateCelestialEvolution(0.5, factors);
  } finally {
    evolveSpeed = previous;
  }
  syncControls();
  toast('已执行一步瞬时演化 · 倍率已恢复');
});

function togglePause() {
  running = !running;
  document.getElementById('btnPlay').textContent = running ? '暂停' : '继续';
  toast(running ? '模拟继续' : '模拟已暂停');
}

const FLAG_LABELS = {
  trails: '轨迹', orbits: '轨道预测', rings: '定轨环', labels: '标签',
  grid: '时空网格', fragments: '碰撞碎片', lens: '引力透镜',
  tidal: '潮汐撕裂', reltime: '固有时显示', vectors: '引力矢量', evolution: '演化'
};
function toggleFlag(f) {
  if (!(f in flags)) return;
  flags[f] = !flags[f];
  const btn = document.querySelector('[data-flag="' + f + '"]');
  if (btn) btn.classList.toggle('on', flags[f]);
  if (f === 'trails' && !flags[f]) world.bodies.forEach(b => { b.trail.length = 0; b.trailDir = null; });
  if (f === 'orbits') {
    if (flags[f]) updatePrediction();
    else predictPath = [];
  }
  if (f === 'tidal' && !flags[f]) {
    world.bodies.forEach(b => { b.tearing = 0; b.tearTarget = null; });
  }
}
document.querySelectorAll('[data-flag]').forEach(btn => {
  btn.addEventListener('click', () => toggleFlag(btn.dataset.flag));
});

document.getElementById('btnFocus').addEventListener('click', () => {
  if (!selected) return;
  if (camera.follow === selected) {
    camera.follow = null;
    toast('已解除跟随');
    refreshInspector();
  } else {
    focusBody(selected);
  }
});
document.getElementById('btnDelete').addEventListener('click', () => {
  if (!selected) return;
  const name = selected.name;
  selected.alive = false;
  world.bodies = world.bodies.filter(b => b !== selected);
  selected = null;
  camera.follow = null;
  predictPath = [];
  refreshInspector();
  refreshList();
  toast('已删除：' + name);
});
document.getElementById('inspMassSlider').addEventListener('input', e => {
  if (!selected) return;
  const m = Math.pow(10, parseFloat(e.target.value));
  selected.setMass(m);
  selected.orbit = null;
  computeAccelerations();
  refreshInspector();
});

document.getElementById('inspDensitySlider').addEventListener('input', e => {
  if (!selected) return;
  selected.setDensity(Math.pow(10, parseFloat(e.target.value)));
  refreshInspector();
});

['velX', 'velY', 'velZ'].forEach((id, idx) => {
  document.getElementById(id).addEventListener('change', () => {
    if (!selected) return;
    const val = parseFloat(document.getElementById(id).value);
    if (!isFinite(val)) { refreshInspector(); return; }
    if (idx === 0) selected.velocity.x = val;
    else if (idx === 1) selected.velocity.y = val;
    else selected.velocity.z = val;
    selected.orbit = null;
    updatePrediction();
  });
});

const resPEl = document.getElementById('resP');
const resQEl = document.getElementById('resQ');
document.querySelectorAll('#ratioChips button').forEach(btn => {
  btn.addEventListener('click', () => {
    resPEl.value = btn.dataset.p;
    resQEl.value = btn.dataset.q;
    document.querySelectorAll('#ratioChips button').forEach(b => b.classList.toggle('on', b === btn));
  });
});
[resPEl, resQEl].forEach(el => {
  el.addEventListener('input', () => {
    document.querySelectorAll('#ratioChips button').forEach(b => b.classList.remove('on'));
  });
});

document.getElementById('btnResonate').addEventListener('click', () => {
  if (!selected) { toast('请先选中一个天体'); return; }
  const pNum = clamp(parseInt(resPEl.value, 10) || 2, 1, 9);
  const qNum = clamp(parseInt(resQEl.value, 10) || 1, 1, 9);
  const v = document.getElementById('resRef').value;
  let ref = null;
  if (v !== 'auto') {
    for (let i = 0; i < world.bodies.length; i++) {
      if (String(world.bodies[i].id) === v) { ref = world.bodies[i]; break; }
    }
  }
  applyResonance(selected, pNum, qNum, ref);
});

document.getElementById('btnHelp').addEventListener('click', () => {
  document.getElementById('helpModal').classList.remove('hidden');
});
document.getElementById('btnEngine').addEventListener('click', () => {
  document.getElementById('enginePanel').classList.toggle('hidden');
});
document.querySelectorAll('[data-close-modal]').forEach(el => {
  el.addEventListener('click', () => {
    el.closest('.modal').classList.add('hidden');
  });
});
document.getElementById('helpModal').addEventListener('click', e => {
  if (e.target.id === 'helpModal') e.currentTarget.classList.add('hidden');
});

document.querySelectorAll('[data-close]').forEach(btn => {
  btn.addEventListener('click', () => {
    document.getElementById(btn.dataset.close).classList.remove('open');
  });
});
document.getElementById('btnPanelLeft').addEventListener('click', () => {
  document.getElementById('leftPanel').classList.toggle('open');
  document.getElementById('rightPanel').classList.remove('open');
});
document.getElementById('btnPanelRight').addEventListener('click', () => {
  document.getElementById('rightPanel').classList.toggle('open');
  document.getElementById('leftPanel').classList.remove('open');
});

window.addEventListener('keydown', e => {
  const tag = (e.target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || tag === 'BUTTON') return;
  if (e.code === 'Space') { e.preventDefault(); togglePause(); }
  else if (e.key === 'v' || e.key === 'V') { toggleFlag('vectors'); toast('引力矢量 ' + (flags.vectors ? '已开启' : '已关闭')); }
  else if (e.key === 'l' || e.key === 'L') { toggleFlag('lens'); toast('引力透镜 ' + (flags.lens ? '已开启' : '已关闭')); }
  else if (e.key === 't' || e.key === 'T') { toggleFlag('tidal'); toast('潮汐撕裂 ' + (flags.tidal ? '已开启' : '已关闭')); }
  else if (e.key === 'r' || e.key === 'R') {
    if (PRESETS.some(function (p) { return p.key === world.preset; })) loadPreset(world.preset);
    else toast('当前是导入的宇宙，没有可重置的预设');
  }
  else if (e.key === 'f' || e.key === 'F') { if (selected) focusBody(selected); }
  else if (e.key === 'Delete' || e.key === 'Backspace') {
    if (selected) document.getElementById('btnDelete').click();
  } else if (e.key === 'Escape') {
    setSpawn(false);
    camera.follow = null;
    document.querySelectorAll('.modal').forEach(m => m.classList.add('hidden'));
    document.querySelectorAll('.panel.open').forEach(p => p.classList.remove('open'));
  }
});


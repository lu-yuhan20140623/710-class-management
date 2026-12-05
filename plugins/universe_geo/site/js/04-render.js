'use strict';

/* ================= SECTION: render ================= */
function drawBackground() {
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
}

function drawStarDome(t) {
  const focal = camera.focal;
  const cx = W * 0.5, cy = H * 0.5;
  const buckets = [[], [], [], [], []];
  const bright = [];
  const bhScreens = [];
  if (flags.lens) {
    const pr = { x: 0, y: 0, z: 0, visible: false };
    for (let i = 0; i < world.bodies.length; i++) {
      const bh = world.bodies[i];
      if (!bh.alive || !isBH(bh)) continue;
      camera.project(bh.position, pr);
      if (!pr.visible) continue;
      const R = Math.min(260, Math.max(38, bh.radius * focal / pr.z * 3.6));
      bhScreens.push({ x: pr.x, y: pr.y, R: R });
    }
  }
  for (let i = 0; i < starDome.length; i++) {
    const s = starDome[i];
    const z = s.x * camera.fwd.x + s.y * camera.fwd.y + s.z * camera.fwd.z;
    if (z <= 0.08) continue;
    const x = s.x * camera.right.x + s.y * camera.right.y + s.z * camera.right.z;
    const y = s.x * camera.up.x + s.y * camera.up.y + s.z * camera.up.z;
    let sx = cx + (x * focal) / z;
    let sy = cy - (y * focal) / z;
    /* 黑洞附近的背景星被向外推开，形成视觉上的爱因斯坦环/透镜空洞 */
    for (let k = 0; k < bhScreens.length; k++) {
      const h = bhScreens[k];
      const dx = sx - h.x, dy = sy - h.y;
      const d = Math.hypot(dx, dy);
      if (d < h.R && d > 0.5) {
        const push = Math.min(180, (h.R * h.R) / (d * 1.7));
        sx += dx / d * push;
        sy += dy / d * push;
      }
    }
    if (sx < -2 || sx > W + 2 || sy < -2 || sy > H + 2) continue;
    const tw = 0.72 + 0.28 * Math.sin(t * 0.0011 + s.phase);
    const a = s.b * tw;
    if (a > 0.72) { bright.push(sx, sy, s.tint, a); continue; }
    const tier = Math.min(4, Math.max(0, Math.floor(a * 6)));
    buckets[tier].push(sx, sy);
  }
  for (let tier = 0; tier < buckets.length; tier++) {
    const arr = buckets[tier];
    if (!arr.length) continue;
    ctx.fillStyle = 'rgba(222,236,255,' + (0.1 + tier * 0.13).toFixed(2) + ')';
    ctx.beginPath();
    for (let i = 0; i < arr.length; i += 2) ctx.rect(arr[i], arr[i + 1], 1, 1);
    ctx.fill();
  }
  for (let i = 0; i < bright.length; i += 4) {
    ctx.fillStyle = bright[i + 2] + bright[i + 3].toFixed(3) + ')';
    const sz = bright[i + 3] > 0.9 ? 1.8 : 1.4;
    ctx.fillRect(bright[i], bright[i + 1], sz, sz);
  }
}

/* 引力透镜：按各天体质量弯折网格，并叠加引力波涟漪的垂直起伏 */
function warpPoint(x, y, z) {
  let wx = x, wy = y, wz = z;
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    if (!b.alive) continue;
    const dx = wx - b.position.x, dy = wy - b.position.y, dz = wz - b.position.z;
    const d2 = dx * dx + dy * dy + dz * dz + SOFT * SOFT;
    const d = Math.sqrt(d2);
    const pull = Math.min((schwarzschild(b.mass) * 3 + b.mass * 0.0006) / d2, d * 0.55);
    wx -= dx / d * pull; wy -= dy / d * pull; wz -= dz / d * pull;
  }
  for (let i = 0; i < gwRipples.length; i++) {
    const rp = gwRipples[i];
    const age = world.simTime - rp.t;
    if (age < 0 || age > 8) continue;
    const d = Math.hypot(wx - rp.x, wz - rp.z);
    const waveR = age * 30;
    const env = Math.exp(-age * 0.42) * Math.exp(-Math.abs(d - waveR) * 0.07) * rp.amp;
    wy += Math.sin((d - waveR) * 0.18) * env * 3.2;
  }
  return _warpOut.set(wx, wy, wz);
}
const _warpOut = new Vector3();
const _gridPoint = new Vector3();

function drawGrid() {
  const EXT = 520;
  ctx.lineWidth = 1;
  const a = V3(0, 0, 0), b = V3(0, 0, 0);
  const A = { x: 0, y: 0, z: 0, visible: false };
  const B = { x: 0, y: 0, z: 0, visible: false };
  const Q = { x: 0, y: 0, z: 0, visible: false };
  for (let i = -10; i <= 10; i++) {
    const v = i * (EXT / 10);
    for (let axis = 0; axis < 2; axis++) {
      if (axis === 0) { a.set(-EXT, 0, v); b.set(EXT, 0, v); }
      else { a.set(v, 0, -EXT); b.set(v, 0, EXT); }
      const za = camera.depthTo(a);
      const zb = camera.depthTo(b);
      if (za <= camera.near && zb <= camera.near) continue;
      if (!flags.lens) {
        camera.project(a, A);
        camera.project(b, B);
        if (!A.visible || !B.visible) continue;
      }
      const fade = i === 0 ? 0.16 : flags.lens ? 0.07 : 0.055;
      ctx.strokeStyle = 'rgba(110,200,255,' + fade + ')';
      ctx.beginPath();
      if (flags.lens) {
        let prev = false;
        const steps = 26;
        for (let k = 0; k <= steps; k++) {
          const t = k / steps;
          _gridPoint.set(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t);
          const wp = warpPoint(_gridPoint.x, _gridPoint.y, _gridPoint.z);
          camera.project(wp, Q);
          if (Q.visible) {
            if (prev) ctx.lineTo(Q.x, Q.y);
            else ctx.moveTo(Q.x, Q.y);
            prev = true;
          } else prev = false;
        }
      } else {
        ctx.moveTo(A.x, A.y);
        ctx.lineTo(B.x, B.y);
      }
      ctx.stroke();
    }
  }
  // 中心十字
  ctx.strokeStyle = 'rgba(180,120,255,.28)';
  const O = { x: 0, y: 0, z: 0, visible: false };
  camera.project(V3(0, 0, 0), O);
  if (O.visible) {
    ctx.beginPath();
    ctx.arc(O.x, O.y, 4, 0, TAU);
    ctx.stroke();
  }
}

const tmpProj = { x: 0, y: 0, z: 0, visible: false };

function drawTrails() {
  if (!flags.trails) return;
  ctx.lineWidth = 1.15;
  ctx.lineCap = 'round';
  for (let k = 0; k < world.bodies.length; k++) {
    const b = world.bodies[k];
    const tr = b.trail;
    if (tr.length < 3) continue;
    if (camera.depthTo(b.position) <= camera.near) continue;
    const dim = b.mass > 200 ? 0.16 : 0.13;
    ctx.strokeStyle = b.color;
    ctx.globalAlpha = dim;
    ctx.beginPath();
    let prev = false;
    for (let i = 0; i < tr.length; i++) {
      camera.project(tr[i], tmpProj);
      if (tmpProj.visible) {
        if (prev) ctx.lineTo(tmpProj.x, tmpProj.y);
        else ctx.moveTo(tmpProj.x, tmpProj.y);
        prev = true;
      } else prev = false;
    }
    ctx.stroke();

    if (tr.length > 8) {
      ctx.globalAlpha = dim * 2.4;
      ctx.beginPath();
      prev = false;
      for (let i = Math.floor(tr.length * 0.55); i < tr.length; i++) {
        camera.project(tr[i], tmpProj);
        if (tmpProj.visible) {
          if (prev) ctx.lineTo(tmpProj.x, tmpProj.y);
          else ctx.moveTo(tmpProj.x, tmpProj.y);
          prev = true;
        } else prev = false;
      }
      ctx.stroke();
    }
  }
  ctx.globalAlpha = 1;
}

function drawPrediction() {
  if (!flags.orbits || predictPath.length < 3) return;
  ctx.save();
  ctx.setLineDash([4, 6]);
  ctx.lineWidth = 1;
  ctx.strokeStyle = 'rgba(120,235,255,.5)';
  ctx.beginPath();
  let prev = false;
  for (let i = 0; i < predictPath.length; i++) {
    camera.project(predictPath[i], tmpProj);
    if (tmpProj.visible) {
      if (prev) ctx.lineTo(tmpProj.x, tmpProj.y);
      else ctx.moveTo(tmpProj.x, tmpProj.y);
      prev = true;
    } else prev = false;
  }
  ctx.stroke();
  ctx.restore();
}

const _bhTop = new Vector3();
const _bhPart = new Vector3();
const _gwCenter = new Vector3();

function drawBlackHole(b, R) {
  const pos = b.position;
  const center = { x: 0, y: 0, z: 0, visible: false };
  camera.project(pos, center);
  if (!center.visible) return;
  const rad = Math.max(2.2, R);
  const top = { x: 0, y: 0, z: 0, visible: false };

  ctx.save();
  ctx.globalCompositeOperation = 'lighter';
  for (const dir of [-1, 1]) {
    _bhTop.set(pos.x, pos.y + dir * b.radius * 7, pos.z);
    camera.project(_bhTop, top);
    if (!top.visible) continue;
    const grad = ctx.createLinearGradient(center.x, center.y, top.x, top.y);
    grad.addColorStop(0, 'rgba(180,220,255,0.26)');
    grad.addColorStop(0.45, 'rgba(120,180,255,0.09)');
    grad.addColorStop(1, 'rgba(80,140,255,0)');
    const nx = top.y - center.y, ny = -(top.x - center.x);
    const nl = Math.hypot(nx, ny) || 1;
    const ux = nx / nl, uy = ny / nl;
    const w1 = rad * 0.5, w2 = rad * 2.1;
    ctx.beginPath();
    ctx.moveTo(center.x + ux * w1, center.y + uy * w1);
    ctx.lineTo(top.x + ux * w2, top.y + uy * w2);
    ctx.lineTo(top.x - ux * w2, top.y - uy * w2);
    ctx.lineTo(center.x - ux * w1, center.y - uy * w1);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();
  }
  ctx.restore();

  ctx.save();
  ctx.translate(center.x, center.y);
  ctx.scale(1, 0.32);
  const dg = ctx.createRadialGradient(0, 0, rad * 1.05, 0, 0, rad * 7.5);
  dg.addColorStop(0, 'rgba(255,170,70,0.34)');
  dg.addColorStop(0.38, 'rgba(255,110,35,0.12)');
  dg.addColorStop(1, 'rgba(255,60,20,0)');
  ctx.fillStyle = dg;
  ctx.beginPath();
  ctx.arc(0, 0, rad * 7.5, 0, TAU);
  ctx.fill();
  ctx.restore();

  const shadow = ctx.createRadialGradient(center.x, center.y, rad * 0.7, center.x, center.y, rad * 4.8);
  shadow.addColorStop(0, 'rgba(0,0,0,0.96)');
  shadow.addColorStop(0.45, 'rgba(0,0,0,0.55)');
  shadow.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = shadow;
  ctx.beginPath();
  ctx.arc(center.x, center.y, rad * 4.8, 0, TAU);
  ctx.fill();

  if (b.disk) {
    const pr = { x: 0, y: 0, z: 0, visible: false };
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    for (let i = 0; i < b.disk.length; i++) {
      const d = b.disk[i];
      const ang = d.a + world.simTime * 3.2 / Math.pow(Math.max(d.r / Math.max(b.radius, 0.1), 1), 1.5);
      _bhPart.set(pos.x + Math.cos(ang) * d.r, pos.y + d.h, pos.z + Math.sin(ang) * d.r);
      camera.project(_bhPart, pr);
      if (!pr.visible) continue;
      const hot = clamp(1 - (d.r / Math.max(b.radius, 0.1) - 1.5) / 4.4, 0, 1);
      const size = Math.max(0.6, d.s * rad * 0.045);
      ctx.fillStyle = hot > 0.62 ? 'rgba(255,235,180,0.92)'
        : hot > 0.3 ? 'rgba(255,165,75,0.8)' : 'rgba(255,95,35,0.68)';
      ctx.beginPath();
      ctx.arc(pr.x, pr.y, size, 0, TAU);
      ctx.fill();
    }
    ctx.restore();
  }

  ctx.fillStyle = '#000';
  ctx.beginPath();
  ctx.arc(center.x, center.y, rad, 0, TAU);
  ctx.fill();
  const ring = ctx.createRadialGradient(center.x, center.y, rad * 1.02, center.x, center.y, rad * 1.75);
  ring.addColorStop(0, 'rgba(255,215,130,0.95)');
  ring.addColorStop(0.45, 'rgba(255,125,45,0.35)');
  ring.addColorStop(1, 'rgba(255,80,20,0)');
  ctx.save();
  ctx.beginPath();
  ctx.arc(center.x, center.y, rad * 1.75, 0, TAU);
  ctx.arc(center.x, center.y, rad * 1.02, 0, TAU, true);
  ctx.clip();
  ctx.fillStyle = ring;
  ctx.fillRect(center.x - rad * 2, center.y - rad * 2, rad * 4, rad * 4);
  ctx.restore();
}

function drawJets() {
  if (!jetParticles.length) return;
  const pr = { x: 0, y: 0, z: 0, visible: false };
  ctx.globalCompositeOperation = 'lighter';
  for (let i = 0; i < jetParticles.length; i++) {
    const p = jetParticles[i];
    _gwCenter.set(p.x, p.y, p.z);
    camera.project(_gwCenter, pr);
    if (!pr.visible) continue;
    const r = Math.max(0.6, p.size * camera.focal / pr.z * 1.1);
    const a = clamp(p.life / p.maxLife, 0, 1) * 0.85;
    ctx.globalAlpha = a;
    ctx.fillStyle = 'rgba(180,220,255,1)';
    ctx.beginPath(); ctx.arc(pr.x, pr.y, r, 0, TAU); ctx.fill();
    ctx.globalAlpha = a * 0.35;
    ctx.fillStyle = 'rgba(90,150,255,1)';
    ctx.beginPath(); ctx.arc(pr.x, pr.y, r * 2.6, 0, TAU); ctx.fill();
  }
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
}

function drawGWaves() {
  if (!flags.lens || !gwRipples.length) return;
  const pr = { x: 0, y: 0, z: 0, visible: false };
  ctx.save();
  ctx.lineWidth = 1;
  for (let i = 0; i < gwRipples.length; i++) {
    const rp = gwRipples[i];
    const age = world.simTime - rp.t;
    if (age < 0 || age > 8) continue;
    _gwCenter.set(rp.x, rp.y, rp.z);
    camera.project(_gwCenter, pr);
    if (!pr.visible) continue;
    const radius = age * 30 * camera.focal / pr.z;
    if (radius > 2200) continue;
    ctx.strokeStyle = 'rgba(150,205,255,' + (0.26 * rp.amp * Math.exp(-age * 0.42)).toFixed(3) + ')';
    ctx.beginPath();
    ctx.arc(pr.x, pr.y, radius, 0, TAU);
    ctx.stroke();
  }
  ctx.restore();
}

function arrowHead(x, y, ang, color, size) {
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(x - Math.cos(ang - 0.42) * size, y - Math.sin(ang - 0.42) * size);
  ctx.lineTo(x - Math.cos(ang + 0.42) * size, y - Math.sin(ang + 0.42) * size);
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
}
function drawVectors() {
  if (!flags.vectors || world.bodies.length < 2) return;
  const list = world.bodies.slice().sort((a, b) => b.mass - a.mass).slice(0, 8);
  if (selected && selected.alive && list.indexOf(selected) < 0) list.push(selected);
  const pa = { x: 0, y: 0, z: 0, visible: false };
  const pb = { x: 0, y: 0, z: 0, visible: false };
  ctx.save();
  ctx.setLineDash([5, 7]);
  ctx.lineWidth = 1;
  for (let i = 0; i < list.length; i++) {
    for (let j = i + 1; j < list.length; j++) {
      camera.project(list[i].position, pa);
      camera.project(list[j].position, pb);
      if (!pa.visible || !pb.visible) continue;
      ctx.strokeStyle = 'rgba(255,214,64,.16)';
      ctx.beginPath(); ctx.moveTo(pa.x, pa.y); ctx.lineTo(pb.x, pb.y); ctx.stroke();
      const mx = (pa.x + pb.x) / 2, my = (pa.y + pb.y) / 2;
      const ang = Math.atan2(pb.y - pa.y, pb.x - pa.x);
      arrowHead(mx, my, ang, 'rgba(255,214,64,.55)', 6);
      arrowHead(mx, my, ang + Math.PI, 'rgba(255,214,64,.55)', 6);
    }
  }
  ctx.setLineDash([]);
  const tip = { x: 0, y: 0, z: 0, visible: false };
  for (let i = 0; i < list.length; i++) {
    const b = list[i];
    const acc = b.rigidbody.acceleration;
    const mag = acc.length();
    if (mag < 1e-9) continue;
    camera.project(b.position, pa);
    _bhPart.set(b.position.x + acc.x / mag * clamp(Math.log10(1 + mag * 8) * 3, 0.6, 12),
      b.position.y + acc.y / mag * clamp(Math.log10(1 + mag * 8) * 3, 0.6, 12),
      b.position.z + acc.z / mag * clamp(Math.log10(1 + mag * 8) * 3, 0.6, 12));
    camera.project(_bhPart, tip);
    if (!pa.visible || !tip.visible) continue;
    ctx.strokeStyle = 'rgba(64,168,255,.8)';
    ctx.lineWidth = 1.6;
    ctx.beginPath(); ctx.moveTo(pa.x, pa.y); ctx.lineTo(tip.x, tip.y); ctx.stroke();
    arrowHead(tip.x, tip.y, Math.atan2(tip.y - pa.y, tip.x - pa.x), 'rgba(64,168,255,.9)', 7);
  }
  ctx.restore();
}

function drawBodies() {
  const visible = [];
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    const z = camera.depthTo(b.position);
    b._z = z;
    if (z <= camera.near) { b._sx = -9999; b._r = 0; continue; }
    camera.project(b.position, tmpProj);
    b._sx = tmpProj.x;
    b._sy = tmpProj.y;
    b._r = (b.radius * camera.focal) / z;
    if (isBH(b)) b._r = Math.max(b._r, 2.2);
    visible.push(b);
  }
  visible.sort((a, b) => b._z - a._z);

  for (let i = 0; i < visible.length; i++) {
    const b = visible[i];
    const R = Math.min(b._r, 6000);
    if (isBH(b)) { drawBlackHole(b, Math.max(R, 2.2)); continue; }
    if (R <= 0.35) {
      ctx.fillStyle = b.color;
      ctx.globalAlpha = 0.8;
      ctx.beginPath();
      ctx.arc(b._sx, b._sy, 0.9, 0, TAU);
      ctx.fill();
      ctx.globalAlpha = 1;
      continue;
    }
    const sp = getSprites(b.color);
    if (R < 1.4) {
      ctx.fillStyle = lighten(b.color, 0.35);
      ctx.beginPath();
      ctx.arc(b._sx, b._sy, R + 0.5, 0, TAU);
      ctx.fill();
      continue;
    }
    /* 亮度只读 luminosity，不改写 glow；保持演化模块的写入边界 */
    let lumBoost = 0;
    if (!isBH(b) && Number.isFinite(b.luminosity)) {
      lumBoost = clamp(Math.log10(1 + Math.max(0, b.luminosity)) / 4, 0, 1.2);
    }
    const glowR = R * (isStarLike(b) ? 3.4 : 2.4) * (1 + lumBoost * 0.28);
    if (glowR < 9000) {
      ctx.globalCompositeOperation = 'lighter';
      ctx.globalAlpha = clamp(0.35 + b.glow * 0.35 + lumBoost * 0.3, 0, 1);
      ctx.drawImage(sp.glow, b._sx - glowR, b._sy - glowR, glowR * 2, glowR * 2);
      ctx.globalCompositeOperation = 'source-over';
      ctx.globalAlpha = 1;
    }
    ctx.drawImage(sp.core, b._sx - R, b._sy - R, R * 2, R * 2);

    if (b.flash > 0) {
      ctx.globalCompositeOperation = 'lighter';
      const fr = R * (1 + (1 - b.flash) * 2.2);
      ctx.globalAlpha = b.flash * 0.55;
      ctx.drawImage(sp.glow, b._sx - fr, b._sy - fr, fr * 2, fr * 2);
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = 'source-over';
      b.flash = Math.max(0, b.flash - 0.02);
    }
    if (b.type === 'compact' || b.type === 'whitedwarf' || b.type === 'neutronstar') {
      for (let k = 0; k < 2; k++) {
        const ph = (world.simTime * 1.4 + k * 0.5) % 1;
        const rr = R * (1 + ph * 3.4);
        ctx.strokeStyle = 'rgba(160,210,255,' + (0.5 * (1 - ph)).toFixed(3) + ')';
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.arc(b._sx, b._sy, rr, 0, TAU);
        ctx.stroke();
      }
    }
    if (b.tearing > 0) {
      const t = world.simTime * 5;
      ctx.strokeStyle = 'rgba(255,160,80,.75)';
      ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(b._sx, b._sy, R * (1.4 + 0.2 * Math.sin(t)), 0, TAU); ctx.stroke();
      ctx.strokeStyle = 'rgba(255,100,40,.4)';
      ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.arc(b._sx, b._sy, R * (1.9 + 0.25 * Math.sin(t + 1.5)), 0, TAU); ctx.stroke();
    }
  }
}

function drawParticles() {
  if (!world.particles.length) return;
  ctx.globalCompositeOperation = 'lighter';
  for (let i = 0; i < world.particles.length; i++) {
    const p = world.particles[i];
    camera.project(p, tmpProj);
    if (!tmpProj.visible) continue;
    const r = Math.max(0.7, p.size * camera.focal / tmpProj.z * 0.9);
    ctx.globalAlpha = clamp(p.life, 0, 1) * 0.9;
    ctx.fillStyle = p.color;
    ctx.beginPath();
    ctx.arc(tmpProj.x, tmpProj.y, r, 0, TAU);
    ctx.fill();
  }
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
}

function drawSelection() {
  if (!selected || !selected.alive) return;
  if (selected._sx < -5000) return;
  const R = Math.max(selected._r, 6);
  const x = selected._sx, y = selected._sy;

  ctx.save();
  ctx.strokeStyle = 'rgba(120,235,255,.85)';
  ctx.lineWidth = 1.2;
  ctx.setLineDash([3, 5]);
  ctx.beginPath();
  ctx.arc(x, y, R + 10, 0, TAU);
  ctx.stroke();
  ctx.setLineDash([]);

  const tick = Math.max(6, R * 0.5);
  const gap = R + 15;
  ctx.strokeStyle = 'rgba(150,240,255,.95)';
  ctx.lineWidth = 1.4;
  const corners = [[-1, -1], [1, -1], [-1, 1], [1, 1]];
  for (const c of corners) {
    const px = x + c[0] * gap, py = y + c[1] * gap;
    ctx.beginPath();
    ctx.moveTo(px, py + c[1] * tick);
    ctx.lineTo(px, py);
    ctx.lineTo(px + c[0] * tick, py);
    ctx.stroke();
  }

  // 速度矢量
  if (selected.velocity.lengthSq() > 1e-6) {
    const tip = selected.position.clone().addScaled(selected.velocity, 0.9);
    camera.project(tip, tmpProj);
    if (tmpProj.visible) {
      ctx.strokeStyle = 'rgba(255,196,107,.6)';
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(tmpProj.x, tmpProj.y);
      ctx.stroke();
    }
  }
  ctx.restore();
}

function drawLabels() {
  if (!flags.labels) return;
  ctx.font = '11px -apple-system,"PingFang SC",system-ui,sans-serif';
  ctx.textAlign = 'center';
  for (let i = 0; i < world.bodies.length; i++) {
    const b = world.bodies[i];
    if (!b._r || b._sx < -5000) continue;
    const isSel = b === selected;
    if (!isSel && (b.mass < 8 || b._r < 2.2)) continue;
    const y = b._sy - Math.max(b._r, 4) - 12;
    if (y < 60 || y > H - 100) continue;
    ctx.fillStyle = isSel ? 'rgba(180,245,255,.95)' : 'rgba(200,220,240,.55)';
    ctx.fillText(b.name, b._sx, y);
    if (flags.reltime && isSel) {
      const tf = timeFactor(b);
      ctx.font = '10px ui-monospace,monospace';
      ctx.fillStyle = tf < 0.9 ? 'rgba(255,205,120,.95)' : 'rgba(126,224,160,.8)';
      ctx.fillText('τ ' + formatProperTime(b.properTime) + ' · τ/t ' + tf.toFixed(3), b._sx, y - 13);
      ctx.font = '11px -apple-system,"PingFang SC",system-ui,sans-serif';
    }
  }
}

let spawnDrag = null;

/* 投放时的实时轨道预测：连同主天体一起积分，双星下也能画出真实轨迹 */
function computeSpawnTrajectory() {
  if (!spawnDrag) return;
  const conf = SPRITE_PREVIEW[spawnKind];
  const v = spawnDrag.current.clone().sub(spawnDrag.start).mul(0.15);
  if (v.length() > 260) v.mul(260 / v.length());

  const sys = buildPredictionSystem(null, 12);
  const ghost = { mass: conf.mass, p: spawnDrag.start.clone(), v: v.clone(), ax: 0, ay: 0, az: 0 };
  sys.push(ghost);
  spawnDrag.path = integratePrediction(sys, 240, 0.25, sys.length - 1);
  spawnDrag.bound = boundCheck(spawnDrag.start, v, conf.mass);
}

function drawSpawnPreview() {
  if (!spawnDrag) return;
  const s = spawnDrag;
  const sp = SPRITE_PREVIEW[spawnKind];
  camera.project(s.start, tmpProj);
  if (!tmpProj.visible) return;
  const x = tmpProj.x, y = tmpProj.y;
  const z = tmpProj.z;
  const R = Math.max(3, (sp.radius * camera.focal) / z);

  ctx.save();
  ctx.setLineDash([4, 4]);
  ctx.strokeStyle = rgba(sp.color, 0.8);
  ctx.lineWidth = 1.2;
  ctx.beginPath();
  ctx.arc(x, y, R, 0, TAU);
  ctx.stroke();
  ctx.setLineDash([]);

  if (s.path && s.path.length > 2) {
    ctx.save();
    ctx.setLineDash([3, 5]);
    ctx.lineWidth = 1.1;
    ctx.strokeStyle = s.bound ? 'rgba(110,240,200,.6)' : 'rgba(255,130,100,.6)';
    ctx.beginPath();
    let pv = false;
    for (let i = 0; i < s.path.length; i++) {
      camera.project(s.path[i], tmpProj);
      if (tmpProj.visible) {
        if (pv) ctx.lineTo(tmpProj.x, tmpProj.y);
        else ctx.moveTo(tmpProj.x, tmpProj.y);
        pv = true;
      } else pv = false;
    }
    ctx.stroke();
    ctx.restore();
    ctx.font = '10px -apple-system,"PingFang SC",sans-serif';
    ctx.textAlign = 'left';
    ctx.fillStyle = s.bound ? 'rgba(120,245,205,.92)' : 'rgba(255,150,120,.92)';
    ctx.fillText(s.bound ? '束缚轨道 · 稳定' : '逃逸轨道 · 不稳定', x + R + 8, y - 4);
  }

  camera.project(s.current, tmpProj);
  if (tmpProj.visible) {
    const dx = tmpProj.x - x, dy = tmpProj.y - y;
    const len = Math.hypot(dx, dy);
    ctx.strokeStyle = 'rgba(255,196,107,.9)';
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(tmpProj.x, tmpProj.y);
    ctx.stroke();
    if (len > 8) {
      const ang = Math.atan2(dy, dx);
      ctx.beginPath();
      ctx.moveTo(tmpProj.x, tmpProj.y);
      ctx.lineTo(tmpProj.x - 9 * Math.cos(ang - 0.4), tmpProj.y - 9 * Math.sin(ang - 0.4));
      ctx.lineTo(tmpProj.x - 9 * Math.cos(ang + 0.4), tmpProj.y - 9 * Math.sin(ang + 0.4));
      ctx.closePath();
      ctx.fillStyle = 'rgba(255,196,107,.9)';
      ctx.fill();
    }
    const v = s.current.clone().sub(s.start).length() * 0.15;
    ctx.font = '10px ui-monospace,monospace';
    ctx.fillStyle = 'rgba(255,220,180,.9)';
    ctx.textAlign = 'center';
    ctx.fillText('v ' + v.toFixed(1), (x + tmpProj.x) / 2, (y + tmpProj.y) / 2 - 8);
  }
  ctx.restore();
}

let fpsSmooth = 60, fpsTimer = 0, fpsFrames = 0;
let lastFrame = 0;
let hudTimer = 0;

function render(now) {
  camera.update(lastDelta);
  drawBackground();
  drawStarDome(now);
  if (flags.grid) drawGrid();
  drawGWaves();
  drawTrails();
  drawOrbitRings();
  drawPrediction();
  drawBodies();
  drawJets();
  drawParticles();
  drawVectors();
  drawSelection();
  drawLabels();
  drawSpawnPreview();
  metrics.transforms += world.bodies.length;
}


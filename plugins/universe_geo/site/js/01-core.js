/* =========================================================================
   微缩宇宙沙盘 — 纯手写微型 3D 引擎
   组件：Vector3 / Transform / Rigidbody / Ray / Camera / Renderer
   ========================================================================= */
'use strict';

/* ================= SECTION: helpers ================= */
const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
const lerp = (a, b, t) => a + (b - a) * t;
const rand = (a, b) => a + Math.random() * (b - a);
const TAU = Math.PI * 2;

function fmtNum(n) {
  const a = Math.abs(n);
  if (a >= 1e6) return (n / 1e6).toFixed(1) + 'M';
  if (a >= 1e4) return (n / 1e3).toFixed(1) + 'k';
  if (a >= 100) return n.toFixed(0);
  if (a >= 1) return n.toFixed(1);
  if (a === 0) return '0';
  return n.toFixed(2);
}
function fmtCount(n) {
  if (n >= 1e9) return (n / 1e9).toFixed(2) + 'B';
  if (n >= 1e6) return (n / 1e6).toFixed(2) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'k';
  return String(Math.round(n));
}

/* ================= SECTION: math-core ================= */
class Vector3 {
  constructor(x = 0, y = 0, z = 0) { this.x = x; this.y = y; this.z = z; }
  set(x, y, z) { this.x = x; this.y = y; this.z = z; return this; }
  copy(v) { this.x = v.x; this.y = v.y; this.z = v.z; return this; }
  clone() { return new Vector3(this.x, this.y, this.z); }
  add(v) { this.x += v.x; this.y += v.y; this.z += v.z; return this; }
  addScaled(v, s) { this.x += v.x * s; this.y += v.y * s; this.z += v.z * s; return this; }
  sub(v) { this.x -= v.x; this.y -= v.y; this.z -= v.z; return this; }
  subVectors(a, b) { this.x = a.x - b.x; this.y = a.y - b.y; this.z = a.z - b.z; return this; }
  mul(s) { this.x *= s; this.y *= s; this.z *= s; return this; }
  dot(v) { return this.x * v.x + this.y * v.y + this.z * v.z; }
  cross(v) {
    const ax = this.x, ay = this.y, az = this.z;
    this.x = ay * v.z - az * v.y;
    this.y = az * v.x - ax * v.z;
    this.z = ax * v.y - ay * v.x;
    return this;
  }
  length() { return Math.sqrt(this.x * this.x + this.y * this.y + this.z * this.z); }
  lengthSq() { return this.x * this.x + this.y * this.y + this.z * this.z; }
  normalize() {
    const l = this.length();
    if (l > 1e-9) { this.x /= l; this.y /= l; this.z /= l; }
    return this;
  }
  distanceTo(v) {
    const dx = this.x - v.x, dy = this.y - v.y, dz = this.z - v.z;
    return Math.sqrt(dx * dx + dy * dy + dz * dz);
  }
  distanceToSq(v) {
    const dx = this.x - v.x, dy = this.y - v.y, dz = this.z - v.z;
    return dx * dx + dy * dy + dz * dz;
  }
  lerp(v, t) {
    this.x += (v.x - this.x) * t;
    this.y += (v.y - this.y) * t;
    this.z += (v.z - this.z) * t;
    return this;
  }
}
const V3 = (x, y, z) => new Vector3(x, y, z);

/* Transform：位置 / 欧拉旋转 / 缩放 → 4x4 列主序矩阵（真正计算，不只是占位） */
class Transform {
  constructor(position) {
    this.position = position || new Vector3();
    this.rotation = new Vector3();
    this.scale = new Vector3(1, 1, 1);
    this.matrix = new Float32Array(16);
    this.dirty = true;
  }
  updateMatrix() {
    if (!this.dirty) return this.matrix;
    const cx = Math.cos(this.rotation.x), sx = Math.sin(this.rotation.x);
    const cy = Math.cos(this.rotation.y), sy = Math.sin(this.rotation.y);
    const cz = Math.cos(this.rotation.z), sz = Math.sin(this.rotation.z);
    const sx0 = this.scale.x, sy0 = this.scale.y, sz0 = this.scale.z;
    const m = this.matrix;
    m[0] = (cy * cz) * sx0;
    m[1] = (cy * sz) * sx0;
    m[2] = (-sy) * sx0;
    m[3] = 0;
    m[4] = (sx * sy * cz - cx * sz) * sy0;
    m[5] = (sx * sy * sz + cx * cz) * sy0;
    m[6] = (sx * cy) * sy0;
    m[7] = 0;
    m[8] = (cx * sy * cz + sx * sz) * sz0;
    m[9] = (cx * sy * sz - sx * cz) * sz0;
    m[10] = (cx * cy) * sz0;
    m[11] = 0;
    m[12] = this.position.x;
    m[13] = this.position.y;
    m[14] = this.position.z;
    m[15] = 1;
    this.dirty = false;
    return m;
  }
  markDirty() { this.dirty = true; }
}

/* Rigidbody：质量、速度、受力累计与积分 */
class Rigidbody {
  constructor(mass, position) {
    this.transform = new Transform(position);
    this.mass = Math.max(0.01, mass);
    this.invMass = 1 / this.mass;
    this.velocity = new Vector3();
    this.acceleration = new Vector3();
    this.force = new Vector3();
    this.isStatic = false;
  }
  applyForce(f) { if (!this.isStatic) this.force.add(f); }
  clearForce() { this.force.set(0, 0, 0); }
  integrate(dt) {
    if (this.isStatic) return;
    this.velocity.addScaled(this.force, dt * this.invMass);
    this.transform.position.addScaled(this.velocity, dt);
    this.transform.markDirty();
    this.clearForce();
  }
}

/* Ray：射线，提供与球体 / 平面的真实解析求交，用于拾取与投放 */
class Ray {
  constructor(origin, direction) {
    this.origin = origin;
    this.direction = direction;
  }
  intersectSphere(center, radius) {
    const ox = this.origin.x - center.x;
    const oy = this.origin.y - center.y;
    const oz = this.origin.z - center.z;
    const b = ox * this.direction.x + oy * this.direction.y + oz * this.direction.z;
    const c = ox * ox + oy * oy + oz * oz - radius * radius;
    const disc = b * b - c;
    if (disc < 0) return null;
    const sq = Math.sqrt(disc);
    let t = -b - sq;
    if (t > 1e-4) return t;
    t = -b + sq;
    return t > 1e-4 ? t : null;
  }
  intersectPlane(normal, point) {
    const denom = this.direction.x * normal.x + this.direction.y * normal.y + this.direction.z * normal.z;
    if (Math.abs(denom) < 1e-6) return null;
    const ox = point.x - this.origin.x;
    const oy = point.y - this.origin.y;
    const oz = point.z - this.origin.z;
    const t = (ox * normal.x + oy * normal.y + oz * normal.z) / denom;
    if (t <= 1e-4) return null;
    return this.origin.clone().addScaled(this.direction, t);
  }
}

/* ================= SECTION: metrics ================= */
const metrics = {
  gravityPairs: 0, integrals: 0, projections: 0, raycasts: 0, transforms: 0, nbodies: 0,
  lastVec: 0
};

/* ================= SECTION: canvas & camera ================= */
const canvas = document.getElementById('scene');
const ctx = canvas.getContext('2d');
let W = 0, H = 0, dpr = 1;

function resize() {
  dpr = Math.min(window.devicePixelRatio || 1, 2);
  W = window.innerWidth;
  H = window.innerHeight;
  canvas.width = Math.round(W * dpr);
  canvas.height = Math.round(H * dpr);
  canvas.style.width = W + 'px';
  canvas.style.height = H + 'px';
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
window.addEventListener('resize', resize);
resize();

const camera = {
  target: new Vector3(0, 0, 0),
  yaw: 0.85,
  pitch: 0.52,
  dist: 620,
  fov: 55 * Math.PI / 180,
  near: 1,
  focal: 1,
  pos: new Vector3(),
  fwd: new Vector3(0, 0, -1),
  right: new Vector3(1, 0, 0),
  up: new Vector3(0, 1, 0),
  follow: null,
  update(dt) {
    if (this.follow && this.follow.alive) {
      this.target.lerp(this.follow.position, clamp(dt * 5, 0, 1));
    }
    const cp = Math.cos(this.pitch);
    const sp = Math.sin(this.pitch);
    this.pos.set(
      this.target.x + this.dist * cp * Math.cos(this.yaw),
      this.target.y + this.dist * sp,
      this.target.z + this.dist * cp * Math.sin(this.yaw)
    );
    this.fwd.copy(this.target).sub(this.pos).normalize();
    // right = normalize(fwd × worldUp)
    this.right.set(-this.fwd.z, 0, this.fwd.x).normalize();
    // up = right × fwd
    this.up.copy(this.right).cross(this.fwd).normalize();
    this.focal = (H * 0.5) / Math.tan(this.fov * 0.5);
  },
  depthTo(p) {
    return (p.x - this.pos.x) * this.fwd.x + (p.y - this.pos.y) * this.fwd.y + (p.z - this.pos.z) * this.fwd.z;
  },
  project(p, out) {
    const dx = p.x - this.pos.x;
    const dy = p.y - this.pos.y;
    const dz = p.z - this.pos.z;
    const z = dx * this.fwd.x + dy * this.fwd.y + dz * this.fwd.z;
    out.z = z;
    if (z <= this.near) { out.visible = false; return out; }
    const x = dx * this.right.x + dy * this.right.y + dz * this.right.z;
    const y = dx * this.up.x + dy * this.up.y + dz * this.up.z;
    out.x = W * 0.5 + (x * this.focal) / z;
    out.y = H * 0.5 - (y * this.focal) / z;
    out.visible = true;
    metrics.projections++;
    return out;
  }
};
const _proj = { x: 0, y: 0, z: 0, visible: false };

function screenRay(sx, sy) {
  const nx = (sx - W * 0.5) / camera.focal;
  const ny = -(sy - H * 0.5) / camera.focal;
  const dir = new Vector3(
    camera.fwd.x + camera.right.x * nx + camera.up.x * ny,
    camera.fwd.y + camera.right.y * nx + camera.up.y * ny,
    camera.fwd.z + camera.right.z * nx + camera.up.z * ny
  ).normalize();
  return new Ray(camera.pos.clone(), dir);
}

function pointOnViewPlane(sx, sy) {
  const ray = screenRay(sx, sy);
  const hit = ray.intersectPlane(camera.fwd, camera.target);
  metrics.raycasts++;
  return hit;
}

/* ================= SECTION: colors & sprites ================= */
const spriteCache = new Map();

function hexToRgb(hex) {
  let h = hex.replace('#', '');
  if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
  const n = parseInt(h, 16);
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
}
function rgba(hex, a) {
  const c = hexToRgb(hex);
  return 'rgba(' + c.r + ',' + c.g + ',' + c.b + ',' + a + ')';
}
function lighten(hex, t) {
  const c = hexToRgb(hex);
  return 'rgb(' + Math.round(lerp(c.r, 255, t)) + ',' + Math.round(lerp(c.g, 255, t)) + ',' + Math.round(lerp(c.b, 255, t)) + ')';
}
function darken(hex, t) {
  const c = hexToRgb(hex);
  return 'rgb(' + Math.round(c.r * (1 - t)) + ',' + Math.round(c.g * (1 - t)) + ',' + Math.round(c.b * (1 - t)) + ')';
}

function getSprites(color) {
  let s = spriteCache.get(color);
  if (s) return s;

  const core = document.createElement('canvas');
  core.width = core.height = 128;
  const cc = core.getContext('2d');
  const g = cc.createRadialGradient(49, 44, 3, 64, 64, 64);
  g.addColorStop(0, '#ffffff');
  g.addColorStop(0.14, lighten(color, 0.62));
  g.addColorStop(0.5, color);
  g.addColorStop(0.84, darken(color, 0.42));
  g.addColorStop(1, darken(color, 0.82));
  cc.fillStyle = g;
  cc.beginPath();
  cc.arc(64, 64, 63, 0, TAU);
  cc.fill();

  const glow = document.createElement('canvas');
  glow.width = glow.height = 64;
  const gc = glow.getContext('2d');
  const gg = gc.createRadialGradient(32, 32, 0, 32, 32, 32);
  gg.addColorStop(0, rgba(color, 0.6));
  gg.addColorStop(0.28, rgba(color, 0.26));
  gg.addColorStop(0.6, rgba(color, 0.07));
  gg.addColorStop(1, rgba(color, 0));
  gc.fillStyle = gg;
  gc.fillRect(0, 0, 64, 64);

  s = { core: core, glow: glow };
  spriteCache.set(color, s);
  return s;
}

/* ================= SECTION: star dome ================= */
const starDome = [];
(function buildStars() {
  for (let i = 0; i < 1100; i++) {
    const u = Math.random() * 2 - 1;
    const th = Math.random() * TAU;
    const r = Math.sqrt(1 - u * u);
    const warm = Math.random();
    starDome.push({
      x: r * Math.cos(th),
      y: u,
      z: r * Math.sin(th),
      b: 0.18 + Math.random() * 0.75,
      phase: Math.random() * TAU,
      tint: warm > 0.86 ? 'rgba(255,205,150,' : warm < 0.14 ? 'rgba(160,200,255,' : 'rgba(235,245,255,'
    });
  }
})();


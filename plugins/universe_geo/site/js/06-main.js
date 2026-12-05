'use strict';

/* ================= SECTION: loop ================= */
let lastDelta = 0.016;

function frame(now) {
  requestAnimationFrame(frame);
  if (!lastFrame) lastFrame = now;
  let dt = (now - lastFrame) / 1000;
  lastFrame = now;
  dt = clamp(dt, 0.0005, 0.05);
  lastDelta = dt;

  if (running) advance(dt);

  // FPS
  fpsAccum += dt;
  fpsCount++;
  if (fpsAccum > 0.4) {
    fpsSmooth = fpsCount / fpsAccum;
    fpsAccum = 0;
    fpsCount = 0;
  }

  render(now);

  hudAccum += dt;
  if (hudAccum > 0.25) {
    hudAccum = 0;
    refreshHUD();
  }
}

/* ================= SECTION: boot ================= */
loadPreset('solar');
requestAnimationFrame(frame);
setTimeout(function () {
  toast('拖拽旋转 · 滚轮缩放 · V 引力矢量 · L 透镜 · T 潮汐；试试黑洞潮汐场景');
}, 1100);

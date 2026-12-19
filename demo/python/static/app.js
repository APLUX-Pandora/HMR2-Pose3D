'use strict';
const $ = id => document.getElementById(id);

let info = null;
let selected = null;       // {name, url, sample?, file?}
let running = false;
let lastResult = null;     // API response payload
let sourceImg = null;      // loaded HTMLImageElement for 2D overlay
let activePerson = 0;

// 3D orbit camera state
const cam3d = { yaw: 0.35, pitch: 0.18, zoom: 1.0, dragging: false, lastX: 0, lastY: 0 };

const PERSON_COLORS = [
  '#5e50d8', '#1f9d8b', '#e06c38', '#c63d7f',
  '#2c7be5', '#8c5ad9', '#d48b1c', '#2b9348',
];

const LEFT_JOINTS = new Set([1, 4, 7, 10, 13, 16, 18, 20, 22]);
const RIGHT_JOINTS = new Set([2, 5, 8, 11, 14, 17, 19, 21, 23]);

function edgeColor(a, b) {
  if (LEFT_JOINTS.has(a) || LEFT_JOINTS.has(b)) return '#38bdf8';
  if (RIGHT_JOINTS.has(a) || RIGHT_JOINTS.has(b)) return '#fb923c';
  return '#a78bfa';
}

function setStatus(text, error = false) {
  $('status').textContent = text;
  $('status').classList.toggle('error', error);
}

function clearResults() {
  lastResult = null;
  sourceImg = null;
  activePerson = 0;
  $('results').hidden = true;
  $('person-bar').hidden = true;
  $('result-placeholder').hidden = false;
  $('m-persons').textContent = '—';
  $('m-npu').textContent = '—';
  $('m-e2e').textContent = '—';
  $('summary').textContent = 'Ready when you are';
}

function refresh() {
  $('clear').disabled = !selected || running;
  $('estimate').disabled = !selected || running || !info;
  $('input-title').textContent = selected ? selected.name : 'Choose an image';
  $('input-placeholder').hidden = Boolean(selected);
  for (const el of $('samples').children) {
    el.classList.toggle('selected', selected?.sample === el.dataset.name);
  }
  if (!selected) {
    $('inputs').replaceChildren();
  } else {
    const img = new Image();
    img.src = selected.url;
    img.alt = selected.name;
    $('inputs').replaceChildren(img);
  }
}

function selectImage(item) {
  selected = item;
  clearResults();
  refresh();
  setStatus('Click Estimate to run 3D pose estimation on the NPU.');
}

function draw2D() {
  const canvas = $('canvas-2d');
  if (!lastResult || !sourceImg) return;
  const w = sourceImg.naturalWidth || lastResult.width;
  const h = sourceImg.naturalHeight || lastResult.height;
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  ctx.drawImage(sourceImg, 0, 0, w, h);

  const persons = lastResult.persons || [];
  const edges = info?.skeleton?.edges || [];
  const baseLine = Math.max(2, Math.round(Math.min(w, h) / 280));
  const jointR = Math.max(3, Math.round(Math.min(w, h) / 220));
  const fontSize = Math.max(13, Math.round(Math.min(w, h) / 36));

  persons.forEach((p, idx) => {
    const isSelected = idx === activePerson;
    const color = PERSON_COLORS[idx % PERSON_COLORS.length];
    const [x1, y1, x2, y2] = p.bbox;

    ctx.save();
    ctx.globalAlpha = isSelected ? 1.0 : 0.65;
    ctx.strokeStyle = color;
    ctx.lineWidth = isSelected ? baseLine * 1.6 : baseLine;
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);

    const tag = lastResult.detector_used ? `#${p.id} (${p.score.toFixed(2)})` : `#${p.id}`;
    ctx.font = `600 ${fontSize}px Inter, system-ui, sans-serif`;
    const tw = ctx.measureText(tag).width + 10;
    const th = fontSize + 8;
    const ty = Math.max(0, y1 - th);
    ctx.fillStyle = color;
    ctx.fillRect(x1, ty, tw, th);
    ctx.fillStyle = '#ffffff';
    ctx.fillText(tag, x1 + 5, ty + fontSize + 2);

    const pts = p.joints_2d;
    ctx.lineCap = 'round';
    for (const [a, b] of edges) {
      if (!pts[a] || !pts[b]) continue;
      ctx.beginPath();
      ctx.moveTo(pts[a][0], pts[a][1]);
      ctx.lineTo(pts[b][0], pts[b][1]);
      ctx.strokeStyle = edgeColor(a, b);
      ctx.lineWidth = isSelected ? baseLine * 1.4 : baseLine;
      ctx.stroke();
    }
    for (let j = 0; j < pts.length; j++) {
      ctx.beginPath();
      ctx.arc(pts[j][0], pts[j][1], isSelected ? jointR * 1.15 : jointR, 0, Math.PI * 2);
      ctx.fillStyle = isSelected ? '#ffffff' : '#e2e8f0';
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = color;
      ctx.stroke();
    }
    ctx.restore();
  });
}

function project3D(pt, w, h, scale) {
  const cy = Math.cos(cam3d.yaw), sy = Math.sin(cam3d.yaw);
  const cp = Math.cos(cam3d.pitch), sp = Math.sin(cam3d.pitch);
  // Rotate around Y (yaw), then around X (pitch)
  const x1 = pt[0] * cy + pt[2] * sy;
  const z1 = -pt[0] * sy + pt[2] * cy;
  const y2 = pt[1] * cp - z1 * sp;
  const z2 = pt[1] * sp + z1 * cp;
  const dist = 3.2;
  const persp = dist / Math.max(0.6, dist + z2);
  return [
    w * 0.5 + x1 * scale * persp,
    h * 0.5 + y2 * scale * persp,
    z2,
  ];
}

function draw3D() {
  const canvas = $('canvas-3d');
  const rect = canvas.getBoundingClientRect();
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const cw = Math.max(300, Math.round((rect.width || 460) * dpr));
  const ch = Math.max(240, Math.round((rect.height || 340) * dpr));
  if (canvas.width !== cw || canvas.height !== ch) {
    canvas.width = cw;
    canvas.height = ch;
  }
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, cw, ch);

  // Subtle dark slate background for high contrast 3D skeleton
  const bg = ctx.createLinearGradient(0, 0, 0, ch);
  bg.addColorStop(0, '#181b2e');
  bg.addColorStop(1, '#111322');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, cw, ch);

  const persons = lastResult?.persons || [];
  if (!persons.length) {
    ctx.fillStyle = '#94a3b8';
    ctx.font = `${Math.round(14 * dpr)}px Inter, system-ui, sans-serif`;
    ctx.textAlign = 'center';
    ctx.fillText('No person detected', cw / 2, ch / 2);
    return;
  }

  const person = persons[Math.min(activePerson, persons.length - 1)];
  const raw = person.joints_3d || [];
  if (!raw.length) return;

  // Center skeleton around pelvis (joint 0)
  const root = raw[0];
  const centered = raw.map(p => [p[0] - root[0], p[1] - root[1], p[2] - root[2]]);
  let maxExtent = 0.6;
  let floorY = 0.85;
  for (const p of centered) {
    maxExtent = Math.max(maxExtent, Math.hypot(p[0], p[1], p[2]));
    floorY = Math.max(floorY, p[1] + 0.08);
  }
  const scale = (Math.min(cw, ch) * 0.36 * cam3d.zoom) / maxExtent;

  // Draw reference ground grid
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.16)';
  ctx.lineWidth = Math.max(1, dpr);
  const gridHalf = 0.9;
  const gridSteps = 6;
  for (let i = -gridSteps; i <= gridSteps; i++) {
    const t = (i / gridSteps) * gridHalf;
    const a1 = project3D([t, floorY, -gridHalf], cw, ch, scale);
    const a2 = project3D([t, floorY, gridHalf], cw, ch, scale);
    ctx.beginPath(); ctx.moveTo(a1[0], a1[1]); ctx.lineTo(a2[0], a2[1]); ctx.stroke();

    const b1 = project3D([-gridHalf, floorY, t], cw, ch, scale);
    const b2 = project3D([gridHalf, floorY, t], cw, ch, scale);
    ctx.beginPath(); ctx.moveTo(b1[0], b1[1]); ctx.lineTo(b2[0], b2[1]); ctx.stroke();
  }

  const projected = centered.map(p => project3D(p, cw, ch, scale));
  const edges = info?.skeleton?.edges || [];

  // Depth-sort bones (far to near)
  const sortedEdges = edges.map(([a, b]) => ({
    a, b, depth: (projected[a][2] + projected[b][2]) * 0.5,
  })).sort((u, v) => v.depth - u.depth);

  ctx.lineCap = 'round';
  for (const { a, b } of sortedEdges) {
    const pa = projected[a], pb = projected[b];
    ctx.beginPath();
    ctx.moveTo(pa[0], pa[1]);
    ctx.lineTo(pb[0], pb[1]);
    ctx.strokeStyle = edgeColor(a, b);
    ctx.lineWidth = Math.max(2.5, 3.2 * dpr);
    ctx.stroke();
  }

  // Depth-sort joints
  const sortedJoints = projected.map((p, idx) => ({ idx, p })).sort((u, v) => v.p[2] - u.p[2]);
  for (const { idx, p } of sortedJoints) {
    const r = (idx === 0 || idx === 15 ? 4.8 : 3.6) * dpr;
    ctx.beginPath();
    ctx.arc(p[0], p[1], r, 0, Math.PI * 2);
    ctx.fillStyle = idx === 15 ? '#fde047' : '#f8fafc';
    ctx.fill();
    ctx.lineWidth = 1.4 * dpr;
    ctx.strokeStyle = '#312e81';
    ctx.stroke();
  }

  // HUD label inside 3D canvas
  ctx.fillStyle = 'rgba(226, 232, 240, 0.85)';
  ctx.font = `${Math.round(11 * dpr)}px Inter, system-ui, sans-serif`;
  ctx.textAlign = 'left';
  const camT = person.pred_cam_t ? person.pred_cam_t.map(v => v.toFixed(2)).join(', ') : '';
  ctx.fillText(`Person #${person.id} · cam_t=[${camT}]`, 10 * dpr, 18 * dpr);
}

function renderPersonChips() {
  const persons = lastResult?.persons || [];
  const bar = $('person-bar');
  const chips = $('person-chips');
  if (!persons.length) {
    bar.hidden = true;
    return;
  }
  bar.hidden = false;
  chips.replaceChildren(...persons.map((p, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'chip' + (idx === activePerson ? ' active' : '');
    btn.textContent = lastResult.detector_used
      ? `Person #${p.id} (${p.score.toFixed(2)})`
      : `Person #${p.id}`;
    btn.onclick = () => {
      activePerson = idx;
      renderPersonChips();
      draw2D();
      draw3D();
    };
    return btn;
  }));
}

async function estimate() {
  if (!selected || running) return;
  running = true;
  refresh();
  $('progress').hidden = false;
  setStatus('Running 3D human pose estimation on NPU…');

  const form = new FormData();
  form.append('score_threshold', $('score').value);
  if (selected.sample) form.append('sample', selected.sample);
  else form.append('image', selected.file);

  try {
    const response = await fetch('/api/estimate', { method: 'POST', body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);

    lastResult = data;
    activePerson = 0;

    const img = new Image();
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = reject;
      img.src = selected.url;
    });
    sourceImg = img;

    $('result-placeholder').hidden = true;
    $('results').hidden = false;
    renderPersonChips();
    draw2D();
    draw3D();

    const n = data.persons.length;
    $('m-persons').textContent = String(n);
    $('m-npu').textContent = `${data.npu_ms.toFixed(1)} ms`;
    $('m-e2e').textContent = `${data.elapsed_ms.toFixed(1)} ms`;

    const npuDetail = data.detector_used
      ? `YOLOv5 ${data.yolo_ms.toFixed(1)} ms + HMR2 ${data.hmr_ms.toFixed(1)} ms`
      : `HMR2 ${data.hmr_ms.toFixed(1)} ms (centered crop)`;
    $('summary').textContent = `${n} person${n === 1 ? '' : 's'} · ${npuDetail} · E2E ${data.elapsed_ms.toFixed(1)} ms`;
    setStatus(
      n === 0
        ? 'Done. No person detected above the score threshold.'
        : `Done. Estimated ${n} person${n === 1 ? '' : 's'}. Drag the 3D view to inspect.`
    );
  } catch (error) {
    setStatus(error.message || 'Estimation failed.', true);
  } finally {
    running = false;
    $('progress').hidden = true;
    refresh();
  }
}

function setupInteractions() {
  $('score').oninput = () => {
    $('score-value').textContent = Number($('score').value).toFixed(2);
  };
  $('upload').onchange = () => {
    const file = $('upload').files[0];
    if (file) selectImage({ name: file.name, url: URL.createObjectURL(file), file });
    $('upload').value = '';
  };
  $('clear').onclick = () => { selected = null; clearResults(); refresh(); };
  $('estimate').onclick = estimate;
  $('reset-view').onclick = () => {
    cam3d.yaw = 0.35;
    cam3d.pitch = 0.18;
    cam3d.zoom = 1.0;
    draw3D();
  };

  // Click on 2D canvas to pick a person
  $('canvas-2d').addEventListener('click', ev => {
    if (!lastResult || !lastResult.persons.length) return;
    const canvas = $('canvas-2d');
    const rect = canvas.getBoundingClientRect();
    const scaleX = canvas.width / rect.width;
    const scaleY = canvas.height / rect.height;
    const x = (ev.clientX - rect.left) * scaleX;
    const y = (ev.clientY - rect.top) * scaleY;
    for (let i = 0; i < lastResult.persons.length; i++) {
      const [x1, y1, x2, y2] = lastResult.persons[i].bbox;
      if (x >= x1 && x <= x2 && y >= y1 && y <= y2) {
        activePerson = i;
        renderPersonChips();
        draw2D();
        draw3D();
        return;
      }
    }
  });

  // Orbit drag & zoom on 3D canvas
  const c3d = $('canvas-3d');
  c3d.addEventListener('pointerdown', ev => {
    cam3d.dragging = true;
    cam3d.lastX = ev.clientX;
    cam3d.lastY = ev.clientY;
    c3d.classList.add('dragging');
    c3d.setPointerCapture(ev.pointerId);
  });
  c3d.addEventListener('pointermove', ev => {
    if (!cam3d.dragging) return;
    const dx = ev.clientX - cam3d.lastX;
    const dy = ev.clientY - cam3d.lastY;
    cam3d.lastX = ev.clientX;
    cam3d.lastY = ev.clientY;
    cam3d.yaw += dx * 0.01;
    cam3d.pitch = Math.max(-1.25, Math.min(1.25, cam3d.pitch + dy * 0.01));
    draw3D();
  });
  const endDrag = () => { cam3d.dragging = false; c3d.classList.remove('dragging'); };
  c3d.addEventListener('pointerup', endDrag);
  c3d.addEventListener('pointercancel', endDrag);
  c3d.addEventListener('wheel', ev => {
    ev.preventDefault();
    const factor = ev.deltaY < 0 ? 1.1 : 0.9;
    cam3d.zoom = Math.max(0.5, Math.min(2.4, cam3d.zoom * factor));
    draw3D();
  }, { passive: false });
  window.addEventListener('resize', () => { if (lastResult) draw3D(); });
}

async function init() {
  setupInteractions();
  try {
    const response = await fetch('/api/info');
    info = await response.json();
    const m = info.model;
    $('model-badge').textContent = `HMR2-Pose3D · ${m.precision} · ${m.input_size.join('×')}`;
    $('legend').textContent = `${m.name} · ${m.precision} · ${m.num_joints} SMPL joints`;

    const det = info.detector;
    const detBadge = $('detector-badge');
    if (det.enabled) {
      detBadge.textContent = `Detector: ${det.name}`;
      detBadge.className = 'badge ok';
      $('detector-hint').textContent = 'Multi-person YOLOv5s detector active';
      $('score').disabled = false;
    } else {
      detBadge.textContent = 'Fallback: single-person crop';
      detBadge.className = 'badge warn';
      $('detector-hint').textContent = 'No detector configured (pass --yolo-dir or PANDORA_YOLO_MODEL)';
      $('score').disabled = true;
    }
    if (typeof info.default_score === 'number') {
      $('score').value = info.default_score.toFixed(2);
      $('score-value').textContent = info.default_score.toFixed(2);
    }

    $('samples').replaceChildren(...info.samples.map(name => {
      const chip = document.createElement('button');
      chip.className = 'sample';
      chip.dataset.name = name;
      chip.title = name;
      const img = new Image();
      img.src = `/samples/${encodeURIComponent(name)}`;
      img.alt = name;
      chip.append(img);
      chip.onclick = () => selectImage({ name, url: img.src, sample: name });
      return chip;
    }));

    $('indicator').classList.add('ready');
    $('connection').textContent = 'Ready';
    setStatus(det.enabled
      ? 'Pick a sample or upload an image, then click Estimate.'
      : `${det.note} Pick a sample or upload an image, then click Estimate.`);
  } catch {
    setStatus('Cannot reach the Demo. Is the server running?', true);
  } finally {
    $('loading').hidden = true;
    refresh();
  }
}

init();

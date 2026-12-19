'use strict';
const $ = id => document.getElementById(id);
const MAX = 4, HISTORY = 60;
let info = null, slots = [], running = false, stats = null, last = null, timer = null, still = [];
let history = {cpu: [], mem: []};
let startedAt = 0, hideTimer = null, updatingControl = false;

function setStatus(text, error = false) { $('status').textContent = text; $('status').classList.toggle('error', error); }
function filled() { return slots.filter(s => s.type && s.value && !s.busy); }
const gb = bytes => (bytes / 1024 ** 3).toFixed(1);
function rtspUrl(mount) { return `rtsp://${location.hostname}:${info?.rtsp_port || 8554}/${mount}`; }

const emptySlot = () => ({type: '', value: '', label: '', enabled: true});

function showAllModes() {
  const used = slots.filter(s => s.type);
  const modes = new Set((used.length ? used : slots).map(s => s.enabled ? 'pose' : 'none'));
  const sel = $('all-modes');
  const opts = modes.size > 1
    ? [['mixed', 'Mixed'], ['pose', 'HMR2-Pose3D'], ['none', 'No pose']]
    : [['pose', 'HMR2-Pose3D'], ['none', 'No pose']];
  sel.replaceChildren(...opts.map(([v, t]) => new Option(t, v)));
  sel.value = modes.size > 1 ? 'mixed' : [...modes][0] ?? 'pose';
  sel.disabled = running || !info?.available;
}

function showLoading(n) {
  $('loading-title').textContent = 'Initializing pipeline';
  $('loading-note').textContent = info?.detector?.enabled
    ? `Loading YOLOv5s + HMR2-Pose3D for ${n} stream${n > 1 ? 's' : ''}…`
    : `Loading HMR2-Pose3D for ${n} stream${n > 1 ? 's' : ''}…`;
  clearTimeout(hideTimer);
  startedAt = performance.now();
  $('loading').hidden = false;
}

function hideLoading() {
  clearTimeout(hideTimer);
  hideTimer = setTimeout(() => { $('loading').hidden = true; }, Math.max(0, 600 - (performance.now() - startedAt)));
}

function renderSlots() {
  const options = [['', 'Empty'], ...(info?.samples || []).map(n => [`sample:${n}`, n]), ['upload', 'Upload a video…'], ['url', 'Stream address…']];
  $('slots').replaceChildren(...slots.map((slot, i) => {
    const card = document.createElement('div');
    card.className = 'slot' + (slot.type ? ' used' : '');
    const head = document.createElement('div'); head.className = 'slot-head';
    const num = document.createElement('span'); num.textContent = i + 1;
    const select = document.createElement('select'); select.disabled = running || slot.busy;
    select.setAttribute('aria-label', `Input ${i + 1}`);
    for (const [value, text] of options) { const o = document.createElement('option'); o.value = value; o.textContent = text; select.append(o); }
    select.value = slot.type === 'sample' ? `sample:${slot.value}` : slot.type;
    select.onchange = () => choose(i, select.value);
    head.append(num, select);
    card.append(head);
    if (slot.type) {
      const mode = document.createElement('select'); mode.className = 'slot-model'; mode.disabled = running || slot.busy;
      mode.setAttribute('aria-label', `Pose mode of input ${i + 1}`);
      mode.replaceChildren(new Option('HMR2-Pose3D · w8a16', 'pose'), new Option('No pose', 'none'));
      mode.value = slot.enabled ? 'pose' : 'none';
      mode.classList.toggle('none', !slot.enabled);
      mode.onchange = () => { slot.enabled = mode.value === 'pose'; mode.classList.toggle('none', !slot.enabled); showAllModes(); };
      card.append(mode);
    }
    if (slot.type === 'url') {
      const input = document.createElement('input'); input.type = 'text'; input.placeholder = 'rtsp://… or rtmp://host/app/stream';
      input.value = slot.value || ''; input.disabled = running; input.spellcheck = false;
      input.oninput = () => { slot.value = input.value.trim(); refresh(); };
      card.append(input);
    } else if (slot.type === 'upload') {
      const note = document.createElement('span'); note.className = 'slot-note'; note.textContent = slot.label || '';
      card.append(note);
    }
    return card;
  }));
  refresh();
}

function choose(i, value) {
  const slot = slots[i];
  if (value === 'upload') {
    const picker = document.createElement('input'); picker.type = 'file'; picker.accept = 'video/mp4,.mp4';
    picker.onchange = () => { if (picker.files[0]) upload(i, picker.files[0]); else renderSlots(); };
    picker.click();
    Object.assign(slot, {type: 'upload', value: '', label: 'Choose a file…'});
  } else if (value === 'url') Object.assign(slot, {type: 'url', value: '', label: ''});
  else if (value.startsWith('sample:')) Object.assign(slot, {type: 'sample', value: value.slice(7), label: ''});
  else Object.assign(slot, {type: '', value: '', label: ''});
  renderSlots();
}

async function upload(i, file) {
  const slot = slots[i];
  Object.assign(slot, {type: 'upload', value: '', label: `Uploading ${file.name}…`, busy: true}); renderSlots();
  const form = new FormData(); form.append('video', file);
  try {
    const response = await fetch('/api/video/upload', {method: 'POST', body: form});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Upload failed (${response.status})`);
    Object.assign(slot, {value: data.id, label: `${data.name} · ${data.width}×${data.height} · ${data.seconds} s`, busy: false});
    setStatus(`Uploaded ${data.name}.`);
  } catch (error) {
    Object.assign(slot, {type: '', value: '', label: '', busy: false}); setStatus(error.message, true);
  }
  renderSlots();
}

function refresh() {
  const n = filled().length;
  $('start').disabled = running || !info?.available || n === 0;
  $('start').hidden = running; $('stop').hidden = !running;
  $('fill-2').disabled = $('fill-4').disabled = $('clear').disabled = running;
  showAllModes();
  $('interval').disabled = !info?.available;
  $('max-persons').disabled = !info?.available;
  $('score').disabled = !info?.available || !info?.detector?.enabled;
  $('inputs-count').textContent = `${n} of ${MAX} inputs`;
  if (!running) $('inputs-title').textContent = n ? `${n} stream${n > 1 ? 's' : ''}` : 'Up to 4 streams';
}

function fillSamples(count = 2) {
  const names = info?.samples || [];
  if (!names.length) return;
  const k = Math.min(MAX, Math.max(1, count));
  slots = Array.from({length: MAX}, (_, i) => i < k
    ? {type: 'sample', value: names[i % names.length], label: '', enabled: slots[i]?.enabled ?? true}
    : emptySlot());
  renderSlots();
}

async function start() {
  const inputs = filled().map(s => ({type: s.type, value: s.value, enabled: s.enabled}));
  setStatus(`Starting ${inputs.length} stream${inputs.length > 1 ? 's' : ''}…`); $('start').disabled = true;
  showLoading(inputs.length);
  try {
    const response = await fetch('/api/video/start', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        inputs,
        interval: Number($('interval').value),
        max_persons: Number($('max-persons').value),
        score_threshold: Number($('score').value),
      }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Start failed (${response.status})`);
    begin();
  } catch (error) { hideLoading(); setStatus(error.message, true); refresh(); }
}

function begin() {
  running = true; last = null; still = []; history = {cpu: [], mem: []};
  $('url-overview').textContent = rtspUrl('overview'); $('url-zoom').textContent = rtspUrl('zoom');
  $('grid-placeholder').hidden = true;
  renderSlots(); poll();
}

async function stop() {
  $('stop').disabled = true;
  try { await fetch('/api/video/stop', {method: 'POST'}); } catch {}
  $('stop').disabled = false; ended('Stopped.');
}

function ended(message, error = false) {
  running = false; clearTimeout(timer); hideLoading();
  $('grid').replaceChildren(); $('grid-placeholder').hidden = false;
  for (const id of ['url-overview', 'url-zoom']) $(id).textContent = '—';
  for (const id of ['s-overview', 's-zoom']) $(id).textContent = 'Start a session to open the stream.';
  for (const id of ['m-streams', 'm-decoded', 'm-analyses', 'm-inferences', 'm-persons']) $(id).textContent = '—';
  $('clients').textContent = ''; $('video-summary').textContent = '—';
  renderSlots(); setStatus(message, error);
}

async function select(i) {
  const response = await fetch('/api/video/select', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({index: i})});
  const data = await response.json();
  setStatus(response.ok ? `Zoom shows stream ${i + 1}.` : data.error, !response.ok);
}

async function updateLive(endpoint, payload, label) {
  if (!running) return;
  updatingControl = true;
  try {
    const response = await fetch(endpoint, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    setStatus(response.ok ? `${label} updated.` : (data.error || `Request failed (${response.status})`), !response.ok);
  } catch { setStatus('Cannot reach the Demo.', true); }
  finally { updatingControl = false; }
}

function drawGrid(rates, analyses) {
  const g = stats.grid, box = $('grid');
  if (box.childElementCount !== stats.streams.length) {
    box.style.gridTemplateColumns = `repeat(${g}, 1fr)`;
    box.replaceChildren(...stats.streams.map((s, i) => {
      const tile = document.createElement('button'); tile.className = 'stream-tile'; tile.title = `${i + 1}: ${s.name}`;
      tile.onclick = () => select(i);
      for (const cls of ['t-num', 't-name', 't-model', 't-stats']) { const span = document.createElement('span'); span.className = cls; tile.append(span); }
      return tile;
    }));
  }
  stats.streams.forEach((s, i) => {
    const tile = box.children[i];
    still[i] = rates && rates[i] === 0 ? (still[i] || 0) + 1 : 0;
    tile.classList.toggle('selected', i === stats.zoom);
    tile.classList.toggle('ended', still[i] >= 3);
    tile.children[0].textContent = i + 1;
    tile.children[1].textContent = s.name.split('/').pop();
    tile.children[2].textContent = s.enabled
      ? `HMR2-Pose3D · ${s.persons} person${s.persons === 1 ? '' : 's'}`
      : 'No pose';
    const anaText = s.enabled && analyses ? ` · ${analyses[i].toFixed(1)}/s` : '';
    tile.children[3].textContent = still[i] >= 3 ? 'no signal' : `${rates ? rates[i].toFixed(1) : '—'} fps${anaText}`;
  });
}

function chart(canvas, values, max, color) {
  const g = canvas.getContext('2d'), w = canvas.width, h = canvas.height;
  g.clearRect(0, 0, w, h);
  g.strokeStyle = '#ececf3'; g.lineWidth = 1;
  for (const f of [0.25, 0.5, 0.75]) { g.beginPath(); g.moveTo(0, h * f); g.lineTo(w, h * f); g.stroke(); }
  if (values.length < 2) return;
  const x = i => (w * (HISTORY - values.length + i)) / (HISTORY - 1), y = v => h - (h * Math.min(v, max)) / max;
  g.beginPath(); g.moveTo(x(0), h);
  values.forEach((v, i) => g.lineTo(x(i), y(v)));
  g.lineTo(x(values.length - 1), h); g.closePath(); g.fillStyle = color + '22'; g.fill();
  g.beginPath(); values.forEach((v, i) => (i ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v))));
  g.strokeStyle = color; g.lineWidth = 2; g.stroke();
}

function drawLoad() {
  const m = stats.memory;
  history.cpu.push(stats.cpu); history.mem.push(m.used / m.total * 100);
  for (const k of ['cpu', 'mem']) if (history[k].length > HISTORY) history[k].shift();
  $('cpu').textContent = `${stats.cpu}%`;
  $('mem').textContent = `${gb(m.used)} / ${gb(m.total)} GB`;
  $('mem-note').textContent = `Video worker process: ${gb(m.worker)} GB. Hardware video buffers count in the system total, not in the process.`;
  chart($('cpu-chart'), history.cpu, 100, '#5e50d8');
  chart($('mem-chart'), history.mem, 100, '#2e9e8f');
  $('cores').replaceChildren(...stats.cores.map((v, i) => {
    const core = document.createElement('div'); core.className = 'core'; core.title = `Core ${i}`;
    const bar = document.createElement('span'); bar.style.height = `${Math.max(2, v)}%`;
    const label = document.createElement('small'); label.textContent = `${v}%`;
    core.append(bar, label); return core;
  }));
}

async function poll() {
  try {
    stats = await (await fetch('/api/video/stats')).json();
    if (stats.state === 'idle') { ended('The session ended.'); return; }
    if (stats.state === 'error') {
      await fetch('/api/video/stop', {method: 'POST'});
      ended(`The pipeline stopped: ${stats.error}`, true); return;
    }
    const now = performance.now();
    let rates = null, analyses = null;
    if (stats.state === 'playing' && !$('loading').hidden) hideLoading();
    if (!updatingControl) {
      if (typeof stats.interval === 'number' && [...$('interval').options].some(o => o.value === String(stats.interval))) {
        $('interval').value = String(stats.interval);
      }
      if (typeof stats.max_persons === 'number' && [...$('max-persons').options].some(o => o.value === String(stats.max_persons))) {
        $('max-persons').value = String(stats.max_persons);
      }
      if (typeof stats.score_threshold === 'number') {
        $('score').value = stats.score_threshold.toFixed(2);
        $('score-value').textContent = stats.score_threshold.toFixed(2);
      }
    }
    if (last && stats.state === 'playing') {
      const dt = (now - last.t) / 1000;
      rates = stats.streams.map((s, i) => (s.frames - last.frames[i]) / dt);
      analyses = stats.streams.map((s, i) => (s.analyses - last.analyses[i]) / dt);
      const decoded = rates.reduce((a, b) => a + b, 0);
      const inferences = analyses.reduce((a, b) => a + b, 0);
      const active = stats.streams.filter(s => s.enabled).length;
      const each = active ? inferences / active : 0;
      $('m-decoded').textContent = decoded.toFixed(0);
      $('m-analyses').textContent = active ? each.toFixed(1) : '—';
      $('m-inferences').textContent = inferences.toFixed(0);
      $('video-summary').textContent = active
        ? `${active} stream${active > 1 ? 's' : ''} analyzed about ${each.toFixed(1)} times/s each`
        : 'No stream is analyzed';
      for (const name of ['overview', 'zoom']) {
        const o = stats.outputs[name], p = last.outputs[name];
        const fps = (o.frames - p.frames) / dt, mbit = (o.bytes - p.bytes) * 8 / dt / 1e6;
        const what = name === 'overview' ? `${stats.overview_size[0]}×${stats.overview_size[1]}` : `stream ${stats.zoom + 1}`;
        $(`s-${name}`).textContent = `${what} · ${fps.toFixed(0)} fps · ${mbit.toFixed(1)} Mbit/s · ${o.clients} player${o.clients === 1 ? '' : 's'}`;
      }
    }
    last = {t: now, frames: stats.streams.map(s => s.frames), analyses: stats.streams.map(s => s.analyses), outputs: stats.outputs};
    const n = stats.streams.length;
    const persons = stats.streams.reduce((a, s) => a + s.persons, 0);
    $('m-streams').textContent = n;
    $('m-persons').textContent = persons;
    $('inputs-title').textContent = `${n} stream${n > 1 ? 's' : ''} running`;
    $('grid-title').textContent = `${n} stream${n > 1 ? 's' : ''} · ${stats.grid}×${stats.grid} on Overview · click one for Zoom`;
    const z = stats.streams[stats.zoom];
    $('o-zoom').textContent = z ? `Stream ${stats.zoom + 1}: ${z.name.split('/').pop()}` : 'The stream chosen below';
    $('clients').textContent = `${stats.outputs.overview.clients + stats.outputs.zoom.clients} player(s) connected`;
    $('pipeline').textContent = stats.pipeline.replace(/ (?=(multifilesrc|rtspsrc|rtmp2src|input-selector|qtivcomposer|compositor|pandora\w+|hpost\.src_|ypost\.src_))/g, '\n');
    drawGrid(rates, analyses); drawLoad();
    if (stats.state === 'playing' && !$('status').classList.contains('error') && $('status').textContent.startsWith('Starting')) {
      setStatus('Running. Open the addresses above in VLC; click a stream to show it on Zoom.');
    }
  } catch { setStatus('Cannot reach the Demo.', true); }
  if (running) timer = setTimeout(poll, 1000);
}

async function init() {
  $('score').oninput = () => { $('score-value').textContent = Number($('score').value).toFixed(2); };
  $('score').onchange = () => updateLive('/api/video/score', {score_threshold: Number($('score').value)}, 'Score threshold');
  $('interval').onchange = () => updateLive('/api/video/interval', {interval: Number($('interval').value)}, 'Interval');
  $('max-persons').onchange = () => updateLive('/api/video/max-persons', {max_persons: Number($('max-persons').value)}, 'Max persons');
  $('fill-2').onclick = () => fillSamples(2);
  $('fill-4').onclick = () => fillSamples(4);
  $('clear').onclick = () => { slots = Array.from({length: MAX}, emptySlot); renderSlots(); };
  $('all-modes').onchange = () => {
    if ($('all-modes').value !== 'mixed') {
      const enabled = $('all-modes').value === 'pose';
      for (const s of slots) s.enabled = enabled;
    }
    renderSlots();
  };
  $('start').onclick = start; $('stop').onclick = stop;
  for (const button of document.querySelectorAll('.copy')) {
    button.onclick = async () => {
      const target = $(button.dataset.target), text = target.textContent;
      if (!text.startsWith('rtsp://')) return;
      try { await navigator.clipboard.writeText(text); button.textContent = 'Copied'; }
      catch { const r = document.createRange(); r.selectNodeContents(target); getSelection().removeAllRanges(); getSelection().addRange(r); button.textContent = 'Selected'; }
      setTimeout(() => { button.textContent = 'Copy'; }, 1500);
    };
  }
  slots = Array.from({length: MAX}, emptySlot);
  try {
    info = await (await fetch('/api/video/info')).json();
    $('model-badge').textContent = `HMR2-Pose3D · ${info.model?.precision || 'w8a16'}`;
    const det = info.detector || {};
    const detBadge = $('detector-badge');
    if (det.enabled) {
      detBadge.textContent = `Detector: ${det.name}`;
      detBadge.className = 'badge ok';
    } else {
      detBadge.textContent = 'Fallback: single-person crop';
      detBadge.className = 'badge warn';
    }
    if (!info.available) {
      $('connection').textContent = 'Unavailable'; setStatus(info.reason, true);
    } else {
      $('indicator').classList.add('ready'); $('connection').textContent = 'Ready';
      if (info.samples.length) {
        fillSamples(2);
        setStatus(det.enabled
          ? 'Sample streams are ready. Click Start, then open the RTSP addresses in VLC.'
          : `${det.note} Sample streams are ready; click Start.`);
      } else {
        setStatus('No sample videos found in samples/videos/; upload an mp4 or enter an RTSP address.');
      }
    }
    if (info.running) begin();
  } catch { $('connection').textContent = 'Offline'; setStatus('Cannot reach the Demo.', true); }
  renderSlots();
}
init();

// The window logic. Python does the real work through window.pywebview.api
const $ = id => document.getElementById(id);
const engine = () => document.querySelector('[name=engine]:checked').value;
const format = () => document.querySelector('[name=format]:checked').value;
const AA = [1, 5, 8, 11, 16, 32];                     // Workbench anti-aliasing levels
const chosen = { Cycles: 8, EEVEE: 6, Workbench: 2 };  // slider positions
let api, hasFile = false, hasFolder = false, info = null, polling = null;

function message(id, text) { $(id).textContent = text || ''; $(id).hidden = !text; }

function showApp() { $('signin').hidden = true; $('app').hidden = false; if (!polling) poll(); }

async function connect() {
  api = window.pywebview.api;
  const result = await api.init();
  $('login').disabled = false;
  if (result.signedIn) showApp();
  else message('loginNote', result.error);
}
window.addEventListener('pywebviewready', connect);

$('login').onclick = async () => {
  $('login').disabled = true;
  message('loginNote', 'Continue in your browser');
  const result = await api.sign_in();
  $('login').disabled = false;
  message('loginNote', result.ok ? '' : result.error);
  if (result.ok) showApp();
};

// ---- settings ----
function sampleCount() {
  const v = +$('samples').value;
  return engine() === 'Workbench' ? AA[v] : 2 ** v;
}
function setEngine() {
  const wb = engine() === 'Workbench';
  Object.assign($('samples'), { min: 0, max: wb ? AA.length - 1 : 12, step: 1 });
  $('samples').value = chosen[engine()];
  $('sampleValue').value = sampleCount();
}
document.querySelectorAll('[name=engine]').forEach(r => r.onchange = setEngine);
$('samples').oninput = () => { chosen[engine()] = +$('samples').value; $('sampleValue').value = sampleCount(); };
setEngine();
document.querySelectorAll('[name=format]').forEach(r => r.onchange = () => {
  $('mp4').disabled = format() === 'EXR';
  if ($('mp4').disabled) $('mp4').checked = false;
});

const ready = () => $('go').disabled = !(hasFile && hasFolder);

function fillScene() {
  const scene = info && info.scenes.find(s => s.name === $('scene').value);
  if (!scene) return;
  $('camera').replaceChildren(...scene.cameras.map(name => new Option(name, name)));
  // An empty value keeps the file's own camera, including cameras switched by markers
  $('camera').prepend(new Option('Default', ''));
  $('camera').value = '';
  $('w').value = scene.width; $('h').value = scene.height; $('fps').value = scene.fps;
  $('start').value = scene.frame_start; $('end').value = scene.frame_end;
}
$('scene').onchange = fillScene;

$('drop').onclick = async e => {
  e.preventDefault();
  $('filename').textContent = 'Reading…';
  const result = await api.pick_file();
  if (!result.ok || result.cancelled) {
    if (!hasFile) $('filename').textContent = 'Choose .blend';
    message('setupNote', result.error);
    return;
  }
  hasFile = true; info = result.info;
  $('filename').textContent = result.name;
  for (const id of ['w', 'h', 'fps', 'start', 'end']) $(id).value = '';
  const names = info ? info.scenes.map(s => s.name) : [];
  $('scene').replaceChildren(...(names.length ? names.map(n => new Option(n, n)) : [new Option('Default', '')]));
  $('camera').replaceChildren(new Option('Default', ''));
  $('scene').disabled = $('camera').disabled = !names.length;
  if (info) { $('scene').value = info.active_scene; fillScene(); }
  const missing = info ? info.missing_files.length : 0;
  message('setupNote', missing ? `${missing} missing file(s) · pack them in Blender` : result.note);
  ready();
};

$('folder').onclick = async () => {
  const result = await api.pick_folder();
  if (result.path) { hasFolder = true; $('path').textContent = result.path; }
  if (result.error) message('setupNote', result.error);  // keep any file warning
  ready();
};

$('setup').onsubmit = async e => {
  e.preventDefault();
  $('go').disabled = true;
  const result = await api.start({
    engine: engine().toUpperCase(), format: format(), mp4: $('mp4').checked, samples: sampleCount(),
    scene: $('scene').value, camera: $('camera').value, width: $('w').value, height: $('h').value,
    fps: $('fps').value, start: $('start').value, end: $('end').value,
  });
  ready();
  message('setupNote', result.ok ? '' : result.error);
};

// ---- progress ----
const TITLES = { uploading: 'Uploading', waiting: 'Run in Colab', rendering: 'Rendering',
                 done: 'Done', stopped: 'Stopped', error: 'Error' };

function draw(s) {
  const idle = s.phase === 'idle';
  $('setup').hidden = !idle; $('render').hidden = idle;
  if (idle) return;
  const over = s.phase === 'done' || s.phase === 'stopped';
  const pct = s.phase === 'uploading' ? s.upload : s.total ? Math.floor((s.done || 0) / s.total * 100) : 0;
  $('phase').textContent = TITLES[s.phase];
  $('pct').textContent = pct + '%';
  $('total').setAttribute('aria-valuenow', pct);
  $('total').firstChild.style.width = pct + '%';
  const sample = s.phase === 'rendering' && s.sample;
  $('sub').firstChild.style.width = sample ? sample[0] / sample[1] * 100 + '%' : '0';
  message('frameInfo', s.total ? `Saved ${s.done} / ${s.total}` : '');
  message('sampleInfo', sample ? `${s.engine} · ${sample[0]} / ${sample[1]}` : s.engine);
  const left = s.phase === 'rendering' && s.eta ? Math.ceil(s.eta) : 0;
  message('eta', left ? `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')} left` : '');
  message('note', s.phase === 'error' ? s.error : s.note);
  $('colabRun').hidden = !(s.phase === 'waiting' || s.phase === 'error');
  $('open').hidden = !(s.done > 0);
  $('stop').dataset.over = over ? '1' : '';
  $('stopText').textContent = over ? 'New' : s.phase === 'error' ? 'Cancel' : 'Stop';
  $('stopIcon').textContent = over ? 'upload_file' : 'stop';
  const frames = s.frames || [];
  while ($('frames').children.length > frames.length) $('frames').lastChild.remove();
  frames.forEach((f, i) => {
    const cell = $('frames').children[i] || $('frames').appendChild(document.createElement('b'));
    cell.textContent = f.n;
    cell.className = { saved: 'done', rendered: 'got', now: 'now', todo: '' }[f.state];
  });
  $('frames').parentElement.hidden = !frames.length;
}

async function poll() {
  polling = true;
  try { draw(await api.status()); } finally { polling = setTimeout(poll, 1000); }
}

async function act(call) {
  const result = await call();
  if (!result.ok) message($('render').hidden ? 'setupNote' : 'note', result.error);
}
$('colab').onclick = $('colabRun').onclick = () => act(() => api.open_colab());
$('open').onclick = () => act(() => api.open_folder());
$('stop').onclick = () => act(async () => {
  if ($('stop').dataset.over) return api.clear();
  const cancel = $('stopText').textContent === 'Cancel';  // after an error
  const result = await api.stop();
  // Cancel also tells Colab to skip this job, then returns to the setup screen
  return cancel && result.ok ? api.clear() : result;
});

// German Voice Tutor — browser side.
'use strict';

const $ = (id) => document.getElementById(id);
const state = {
  sessionId: null, scenario: null, status: null, scenarios: [], lastScenario: 'free',
  recording: null, busy: false, update: null, hintLevel: 0, inSession: false,
};

// ---------- helpers ----------
async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try { const body = await res.json(); if (body.detail) msg = body.detail; } catch (_) {}
    throw new Error(msg);
  }
  const type = res.headers.get('content-type') || '';
  return type.includes('application/json') ? res.json() : res;
}
const postJSON = (path, body) => api(path, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
});
function toast(text, ms = 3500) {
  const t = $('toast'); t.textContent = text; t.classList.remove('hidden');
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add('hidden'), ms);
}
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
const money = (v) => '$' + (v || 0).toFixed(4);
function scrollDown() { const c = $('chat'); c.scrollTop = c.scrollHeight; }
function add(node) { $('chat').appendChild(node); scrollDown(); return node; }

// ---------- startup ----------
async function init() {
  await refreshStatus();
  const data = await api('/api/scenarios');
  state.scenarios = data.scenarios; state.lastScenario = data.last;
  renderStartScreen();
  updateCost();
  if (state.status.update_configured) checkUpdate(false);
}

async function refreshStatus() {
  state.status = await api('/api/status');
  $('version').textContent = 'v' + state.status.version;
  $('setup-banner').classList.toggle('hidden', state.status.configured);
}

function scenarioById(id) { return state.scenarios.find((s) => s.id === id) || state.scenarios[0]; }

function renderStartScreen() {
  const last = scenarioById(state.lastScenario);
  $('start-sub').textContent = `${last.emoji} ${last.title}`;
  const grid = $('scenario-grid'); grid.innerHTML = '';
  for (const s of state.scenarios) {
    const card = el('button', 'card');
    card.appendChild(el('span', 't', `${s.emoji} ${s.title}`));
    card.appendChild(el('span', 'g', s.goal));
    card.appendChild(el('span', 'lv', s.level));
    card.onclick = () => startScenario(s.id);
    grid.appendChild(card);
  }
}

function showStart() {
  stopSpeaking();
  state.inSession = false; state.sessionId = null;
  $('start').classList.remove('hidden');
  $('chat').classList.add('hidden');
  $('goal-bar').classList.add('hidden');
  renderStartScreen();
}

// ---------- sessions ----------
async function startScenario(id) {
  if (!state.status.configured) { openSettings(); return; }
  const sc = scenarioById(id);
  state.scenario = sc; state.lastScenario = sc.id; state.hintLevel = 0; state.inSession = true;
  updateHintButton();
  $('start').classList.add('hidden');
  $('chat').classList.remove('hidden'); $('chat').innerHTML = '';
  setGoal(sc, 'not_started');
  const pending = add(el('div', 'msg tutor pending', '…'));
  try {
    const data = await postJSON('/api/session/new', { scenario_id: sc.id });
    state.sessionId = data.session_id;
    pending.remove();
    if (data.opening) {
      const t = renderTutor(data.opening.german_reply);
      finishTutor(t, { german_reply: data.opening.german_reply, reply_english: data.opening.reply_english, english_help: '' });
      speakNow([{ text: data.opening.german_reply, lang: 'de' }]);
    } else if (data.error) {
      add(el('div', 'msg error', data.error));
    }
    updateCost(data.totals);
  } catch (e) {
    pending.remove(); add(el('div', 'msg error', 'Could not start: ' + e.message));
  }
}

function setGoal(sc, status) {
  $('goal-bar').classList.remove('hidden');
  $('goal-emoji').textContent = sc.emoji;
  $('goal-title').textContent = sc.title;
  $('goal-desc').textContent = 'Goal: ' + sc.goal;
  const chip = $('goal-chip');
  chip.classList.toggle('hidden', sc.id === 'free');
  chip.className = 'chip' + (sc.id === 'free' ? ' hidden' : '');
  if (status === 'completed') { chip.textContent = '✓ Goal reached'; chip.classList.add('done'); }
  else if (status === 'in_progress') { chip.textContent = 'In progress'; chip.classList.add('progress'); }
  else chip.textContent = 'Not started';
}

async function updateCost(totals) {
  try {
    totals = totals || await api('/api/usage' + (state.sessionId ? `?session_id=${state.sessionId}` : ''));
    $('cost-session').textContent = money(totals.session ? totals.session.cost_usd : 0);
    $('cost-today').textContent = money(totals.today.cost_usd);
    $('cost').title = `All time: ${money(totals.all_time.cost_usd)} · ${totals.all_time.calls} calls`;
  } catch (_) {}
}

// ---------- recording (16 kHz mono WAV) ----------
async function startRecording() {
  if (state.recording || state.busy) return;
  if (!state.status.configured) { openSettings(); return; }
  if (!state.inSession) { await startScenario(state.lastScenario); return; }
  stopSpeaking();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (e) {
    toast('Microphone blocked. Allow mic access in the browser and try again.'); return;
  }
  const ctx = new AudioContext();
  await ctx.audioWorklet.addModule('/static/recorder-worklet.js');
  const source = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, 'recorder-processor');
  const chunks = [];
  node.port.onmessage = (ev) => chunks.push(ev.data);
  source.connect(node);
  state.recording = { stream, ctx, node, source, chunks, started: performance.now() };
  $('btn-mic').classList.add('recording');
  $('btn-mic').setAttribute('aria-label', 'Stop recording');
  $('mic-state').textContent = 'Listening… tap again (or release Space) to send';
}

async function stopRecording() {
  const rec = state.recording;
  if (!rec) return;
  state.recording = null;
  const seconds = (performance.now() - rec.started) / 1000;
  rec.source.disconnect(); rec.node.disconnect();
  rec.stream.getTracks().forEach((t) => t.stop());
  const rate = rec.ctx.sampleRate;
  await rec.ctx.close();
  $('btn-mic').classList.remove('recording');
  $('btn-mic').setAttribute('aria-label', 'Start recording');
  if (seconds < 0.5) { $('mic-state').textContent = 'Too short. Hold a bit longer.'; return; }
  const wav = encodeWav(downsample(merge(rec.chunks), rate, 16000), 16000);
  const form = new FormData();
  form.append('session_id', state.sessionId);
  form.append('audio_seconds', seconds.toFixed(2));
  form.append('audio', new Blob([wav], { type: 'audio/wav' }), 'turn.wav');
  await sendTurn(form, '🎤 …');
}

function merge(chunks) {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const out = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) { out.set(c, offset); offset += c.length; }
  return out;
}
function downsample(input, from, to) {
  if (from === to) return input;
  const ratio = from / to, length = Math.floor(input.length / ratio), out = new Float32Array(length);
  for (let i = 0; i < length; i++) {
    const start = Math.floor(i * ratio), end = Math.min(Math.floor((i + 1) * ratio), input.length);
    let sum = 0; for (let j = start; j < end; j++) sum += input[j];
    out[i] = sum / Math.max(1, end - start);
  }
  return out;
}
function encodeWav(samples, rate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2), v = new DataView(buffer);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, 'RIFF'); v.setUint32(4, 36 + samples.length * 2, true); w(8, 'WAVE'); w(12, 'fmt ');
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, 'data'); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buffer;
}

// ---------- conversation (streamed) ----------
async function sendTurn(form, placeholder) {
  state.busy = true; $('btn-mic').classList.add('busy');
  $('mic-state').textContent = 'Thinking…';
  const pendingUser = add(el('div', 'msg user pending', placeholder));
  let userEl = null, tutorEl = null;
  try {
    const res = await fetch('/api/turn/stream', { method: 'POST', body: form });
    if (!res.ok) {
      let msg = res.statusText;
      try { msg = (await res.json()).detail || msg; } catch (_) {}
      throw new Error(msg);
    }
    await readSSE(res, (event, data) => {
      if (event === 'reply') {
        pendingUser.remove();
        userEl = add(renderUserPlain(data.transcript, form.has('audio')));
        tutorEl = renderTutor(data.german_reply);
        speakNow([{ text: data.german_reply, lang: 'de' }]);
      } else if (event === 'done') {
        finishTurn(userEl, tutorEl, data, form.has('audio'));
      } else if (event === 'error') {
        throw new Error(data.detail);
      }
    });
    state.hintLevel = 0; updateHintButton();
  } catch (e) {
    pendingUser.remove();
    add(el('div', 'msg error', e.message));
  } finally {
    state.busy = false; $('btn-mic').classList.remove('busy');
    $('mic-state').textContent = 'Tap to talk, or hold Space';
  }
}

async function readSSE(res, onEvent) {
  const reader = res.body.getReader(), decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const block = buffer.slice(0, idx); buffer = buffer.slice(idx + 2);
      let event = 'message', data = '';
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) data += line.slice(5).trim();
      }
      onEvent(event, data ? JSON.parse(data) : null);
    }
  }
}

function renderUserPlain(text, wasVoice) {
  const user = el('div', 'msg user');
  user.appendChild(el('span', 'kind', wasVoice ? 'You said' : 'You wrote'));
  user.appendChild(document.createTextNode(text || '(nothing heard)'));
  return user;
}

function finishTurn(userEl, tutorEl, data, wasVoice) {
  const r = data.result;
  if (!userEl) userEl = add(renderUserPlain(data.user_text, wasVoice));
  if (!tutorEl) tutorEl = renderTutor(r.german_reply);

  // Highlight English parts of what I said.
  if (r.segments && r.segments.some((s) => s.lang === 'en')) {
    userEl.innerHTML = '';
    userEl.appendChild(el('span', 'kind', wasVoice ? 'You said' : 'You wrote'));
    r.segments.forEach((seg, i) => {
      if (i) userEl.appendChild(document.createTextNode(' '));
      userEl.appendChild(seg.lang === 'en' ? el('span', 'en-part', seg.text) : document.createTextNode(seg.text));
    });
  }

  const after = [];
  if (r.corrections && r.corrections.length) {
    const box = el('div', 'corrections');
    for (const c of r.corrections) {
      const fix = el('div', 'fix');
      fix.appendChild(el('span', 'from', c.original));
      fix.appendChild(document.createTextNode(' → '));
      fix.appendChild(el('span', 'to', c.corrected));
      fix.appendChild(el('span', 'why', c.explanation));
      box.appendChild(fix);
    }
    after.push(box);
  } else if (data.user_text && r.english_use === 'none') {
    after.push(el('div', 'good-job', '✓ Sounds good'));
  }
  if (r.new_words && r.new_words.length) {
    const words = el('div', 'words');
    for (const w of r.new_words) {
      const chip = el('span', 'word');
      chip.appendChild(document.createTextNode(w.english + ' → '));
      chip.appendChild(el('b', '', w.german));
      chip.title = 'Click to hear it';
      chip.onclick = () => speakNow([{ text: w.german, lang: 'de' }]);
      words.appendChild(chip);
    }
    after.push(words);
  }
  let anchor = userEl;
  for (const node of after) { anchor.after(node); anchor = node; }

  finishTutor(tutorEl, r);
  if (r.english_help) enqueue(helpPieces(r.english_help));

  if (state.scenario) {
    setGoal(state.scenario, r.goal_status);
    if (data.goal_just_completed) {
      add(el('div', 'msg system', '🎉 Goal reached! Keep chatting, or tap "New chat" for another scenario.'));
    }
  }
  updateCost(data.totals);
  scrollDown();
}

function renderTutor(german) {
  const tutor = el('div', 'msg tutor');
  tutor.appendChild(el('div', 'de', german));
  return add(tutor);
}

function finishTutor(tutor, r) {
  const en = el('div', 'en hidden', r.reply_english || '');
  tutor.appendChild(en);
  if (r.english_help) {
    const help = el('div', 'help');
    help.appendChild(document.createTextNode('💡 '));
    for (const p of helpPieces(r.english_help)) {
      help.appendChild(p.lang === 'de' ? el('b', '', p.text) : document.createTextNode(p.text));
    }
    tutor.appendChild(help);
  }
  const tools = el('div', 'tools');
  const bPlay = el('button', '', '🔊 Play'); bPlay.onclick = () => speakNow([{ text: r.german_reply, lang: 'de' }]);
  const bSlow = el('button', '', '🐢 Slower'); bSlow.onclick = () => speakNow([{ text: r.german_reply, lang: 'de', slow: true }]);
  const bEn = el('button', '', 'Show English');
  bEn.onclick = () => { en.classList.toggle('hidden'); bEn.textContent = en.classList.contains('hidden') ? 'Show English' : 'Hide English'; };
  tools.append(bPlay, bSlow, bEn);
  if (r.english_help) {
    const bHelp = el('button', '', '🔊 Help'); bHelp.onclick = () => speakNow(helpPieces(r.english_help));
    tools.append(bHelp);
  }
  tutor.appendChild(tools);
}

// Split "You can say «Das ist teuer.»" into English and German pieces.
function helpPieces(text) {
  const pieces = [], re = /«([^»]+)»/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) pieces.push({ text: text.slice(last, m.index), lang: 'en' });
    pieces.push({ text: m[1], lang: 'de' });
    last = re.lastIndex;
  }
  if (last < text.length) pieces.push({ text: text.slice(last), lang: 'en' });
  return pieces.filter((p) => p.text.trim());
}

// ---------- hint ladder ----------
const HINT_LABELS = ['', 'Idea', 'Key words', 'Sentence start', 'Full sentence'];
function updateHintButton() {
  const b = $('btn-hint');
  b.disabled = !state.inSession || state.hintLevel >= 4;
  b.textContent = state.hintLevel === 0 ? '🆘 Stuck?' : (state.hintLevel >= 4 ? '🆘 That\'s all' : `🆘 More help (${state.hintLevel + 1}/4)`);
}

async function getHint() {
  if (!state.sessionId || state.busy || state.hintLevel >= 4) return;
  const level = state.hintLevel + 1;
  const b = $('btn-hint'); b.disabled = true; b.textContent = 'Thinking…';
  try {
    const data = await postJSON('/api/hint', { session_id: state.sessionId, level });
    state.hintLevel = level;
    const box = el('div', 'msg hint');
    box.appendChild(el('span', 'lvl', `Hint ${level}/4 · ${HINT_LABELS[level]}`));
    if (data.hint.english) box.appendChild(document.createTextNode(data.hint.english));
    if (data.hint.german) box.appendChild(el('span', 'hg', data.hint.german));
    add(box);
    if (data.hint.german && level >= 2) speakNow([{ text: data.hint.german.replace(/…/g, ''), lang: 'de' }]);
    updateCost(data.totals);
  } catch (e) { toast(e.message); }
  updateHintButton();
}

// ---------- speech output (queue, German + English voices) ----------
let queue = [], playing = null, queueToken = 0;

function stopSpeaking() {
  queue = []; queueToken++;
  if (playing && playing.pause) playing.pause();
  playing = null;
  if (window.speechSynthesis) speechSynthesis.cancel();
}
function speakNow(items) { stopSpeaking(); enqueue(items); }
function enqueue(items) {
  queue.push(...items);
  if (!playing) playNext(queueToken);
}
async function playNext(token) {
  if (token !== queueToken) return;
  const item = queue.shift();
  if (!item) { playing = null; return; }
  playing = { pause() {} };
  try { await speakPiece(item, token); } catch (_) {}
  if (token === queueToken) { playing = null; playNext(token); }
}

async function speakPiece({ text, lang, slow }, token) {
  if (!text || !text.trim()) return;
  const st = state.status;
  const piperOk = st.tts_engine === 'piper' && st.tts.piper_installed && st.tts.ready && st.tts.ready[lang];
  if (piperOk) {
    try {
      const res = await fetch('/api/tts', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, slow: !!slow, lang }),
      });
      if (!res.ok) throw new Error('tts failed');
      const url = URL.createObjectURL(await res.blob());
      if (token !== queueToken) { URL.revokeObjectURL(url); return; }
      const audio = new Audio(url);
      playing = audio;
      await new Promise((resolve) => {
        audio.onended = audio.onerror = audio.onpause = resolve;
        audio.play().catch(resolve);
      });
      URL.revokeObjectURL(url);
      return;
    } catch (_) { /* fall through to browser voice */ }
  }
  if (!window.speechSynthesis || token !== queueToken) return;
  await new Promise((resolve) => {
    const u = new SpeechSynthesisUtterance(text);
    u.lang = lang === 'en' ? 'en-US' : 'de-DE';
    u.rate = slow ? 0.75 : 1;
    const voice = speechSynthesis.getVoices().find((v) => v.lang && v.lang.startsWith(lang));
    if (voice) u.voice = voice;
    u.onend = u.onerror = resolve;
    speechSynthesis.speak(u);
  });
}

// ---------- settings ----------
async function openSettings() {
  const s = await api('/api/settings');
  $('s-key').value = s.gemini_api_key;
  $('s-model').value = s.model;
  $('s-pin').value = s.price_input_per_m;
  $('s-pout').value = s.price_output_per_m;
  $('s-tts').value = s.tts_engine;
  $('s-repo').value = s.github_repo;
  $('s-token').value = s.github_token;
  $('update-status').textContent = '';
  refreshVoiceStatus();
  $('settings').showModal();
}

async function saveSettings() {
  try {
    await postJSON('/api/settings', {
      gemini_api_key: $('s-key').value,
      model: $('s-model').value.trim(),
      price_input_per_m: parseFloat($('s-pin').value) || 0,
      price_output_per_m: parseFloat($('s-pout').value) || 0,
      tts_engine: $('s-tts').value,
      github_repo: $('s-repo').value,
      github_token: $('s-token').value,
    });
    await refreshStatus();
    toast('Settings saved');
    if (state.status.update_configured) checkUpdate(false);
  } catch (e) { toast('Could not save: ' + e.message); }
}

async function loadModels() {
  const btn = $('btn-models'); btn.disabled = true; btn.textContent = 'Loading…';
  try {
    await postJSON('/api/settings', { gemini_api_key: $('s-key').value });
    const { models } = await api('/api/models');
    const list = $('model-list'); list.innerHTML = '';
    models.forEach((m) => { const o = document.createElement('option'); o.value = m; list.appendChild(o); });
    toast(`${models.length} models found. Click the Model box to pick one.`);
  } catch (e) { toast(e.message); }
  btn.disabled = false; btn.textContent = 'Load list';
}

async function refreshVoiceStatus() {
  const v = await api('/api/voice/status');
  const btn = $('btn-voice'), label = $('voice-status');
  if (!v.piper_installed) { label.textContent = 'Piper is not installed; using browser voices.'; btn.disabled = true; return; }
  if (v.download.state === 'running') {
    label.textContent = `Downloading ${v.download.current || ''}… ${Math.round(v.download.progress * 100)}%`;
    btn.disabled = true;
    setTimeout(refreshVoiceStatus, 800); return;
  }
  const allReady = v.ready.de && v.ready.en;
  btn.disabled = allReady;
  if (allReady) label.textContent = '✓ German and English voices ready';
  else if (v.download.state === 'error') label.textContent = 'Download failed: ' + v.download.error;
  else label.textContent = `German voice: ${v.ready.de ? '✓' : 'missing'} · English voice: ${v.ready.en ? '✓' : 'missing'}`;
  if (state.status && JSON.stringify(state.status.tts.ready) !== JSON.stringify(v.ready)) refreshStatus();
}

async function downloadVoice() {
  try { await postJSON('/api/voice/download'); refreshVoiceStatus(); }
  catch (e) { toast(e.message); }
}

// ---------- updates ----------
async function checkUpdate(manual) {
  try {
    const info = await api('/api/update/check');
    state.update = info;
    if (info.update_available) {
      $('update-text').textContent = `Update available: ${info.latest} (you have v${info.current})`;
      $('update-banner').classList.remove('hidden');
    } else {
      $('update-banner').classList.add('hidden');
    }
    if (manual) {
      $('update-status').textContent = info.update_available
        ? `${info.latest} is available` : (info.message || `You're up to date (v${info.current})`);
    }
  } catch (e) { if (manual) $('update-status').textContent = e.message; }
}

async function applyUpdate() {
  const btn = $('btn-update'); btn.disabled = true;
  $('update-text').textContent = 'Updating… your progress is backed up first.';
  try {
    const res = await postJSON('/api/update/apply');
    $('update-text').textContent = `Installed ${res.updated_to}. Restarting…`;
    const target = res.updated_to.replace(/^v/, '');
    const started = Date.now();
    const poll = async () => {
      try {
        const st = await api('/api/status');
        if (st.version === target) { location.reload(); return; }
      } catch (_) {}
      if (Date.now() - started > 120000) {
        $('update-text').textContent = 'Updated. Close the app window and start it again to finish.';
        return;
      }
      setTimeout(poll, 1500);
    };
    setTimeout(poll, 2500);
  } catch (e) {
    $('update-text').textContent = 'Update failed: ' + e.message;
    btn.disabled = false;
  }
}

// ---------- wiring ----------
$('btn-mic').addEventListener('click', () => (state.recording ? stopRecording() : startRecording()));
let spaceDown = false;
document.addEventListener('keydown', (e) => {
  if (e.code !== 'Space' || spaceDown || e.repeat || !state.inSession) return;
  const tag = (document.activeElement && document.activeElement.tagName) || '';
  if (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(tag) || document.querySelector('dialog[open]')) return;
  e.preventDefault(); spaceDown = true; startRecording();
});
document.addEventListener('keyup', (e) => {
  if (e.code !== 'Space' || !spaceDown) return;
  e.preventDefault(); spaceDown = false; stopRecording();
});
$('text-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const text = $('text-input').value.trim();
  if (!text || state.busy) return;
  if (!state.status.configured) { openSettings(); return; }
  if (!state.inSession) await startScenario(state.lastScenario);
  if (!state.sessionId) return;
  $('text-input').value = '';
  stopSpeaking();
  const form = new FormData();
  form.append('session_id', state.sessionId);
  form.append('text', text);
  sendTurn(form, text);
});
$('btn-start').addEventListener('click', () => startScenario(state.lastScenario));
$('btn-new').addEventListener('click', showStart);
$('btn-hint').addEventListener('click', getHint);
$('btn-settings').addEventListener('click', openSettings);
$('link-settings').addEventListener('click', (e) => { e.preventDefault(); openSettings(); });
$('settings').addEventListener('close', () => { if ($('settings').returnValue === 'save') saveSettings(); });
$('btn-models').addEventListener('click', loadModels);
$('btn-voice').addEventListener('click', downloadVoice);
$('btn-check').addEventListener('click', async () => {
  await postJSON('/api/settings', { github_repo: $('s-repo').value, github_token: $('s-token').value });
  $('update-status').textContent = 'Checking…';
  checkUpdate(true);
});
$('btn-update').addEventListener('click', applyUpdate);
$('btn-whatsnew').addEventListener('click', () => {
  if (!state.update) return;
  $('whatsnew-title').textContent = `What's new in ${state.update.name}`;
  $('whatsnew-body').textContent = state.update.notes || 'No notes for this release.';
  $('whatsnew').showModal();
});
if (window.speechSynthesis) speechSynthesis.onvoiceschanged = () => {};
updateHintButton();

init().catch((e) => toast('Could not start: ' + e.message, 8000));

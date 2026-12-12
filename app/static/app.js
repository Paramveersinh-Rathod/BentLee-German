// German Voice Tutor — browser side.
'use strict';

const $ = (id) => document.getElementById(id);
const state = { sessionId: null, status: null, recording: null, busy: false, update: null };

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
function store(key, value) { try { sessionStorage.setItem(key, value); } catch (_) {} }
function recall(key) { try { return sessionStorage.getItem(key); } catch (_) { return null; } }

// ---------- startup ----------
async function init() {
  await refreshStatus();
  state.sessionId = Number(recall('gt_session')) || null;
  if (!state.sessionId) await newSession(false);
  updateCost();
  if (state.status.update_configured) checkUpdate(false);
}

async function refreshStatus() {
  state.status = await api('/api/status');
  $('version').textContent = 'v' + state.status.version;
  $('setup-banner').classList.toggle('hidden', state.status.configured);
}

async function newSession(clear = true) {
  const { session_id } = await postJSON('/api/session/new');
  state.sessionId = session_id; store('gt_session', String(session_id));
  if (clear) {
    $('chat').innerHTML = '';
    $('chat').appendChild(emptyState);
    emptyState.classList.remove('hidden');
    updateCost();
  }
}
const emptyState = $('empty');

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
  const samples = downsample(merge(rec.chunks), rate, 16000);
  const wav = encodeWav(samples, 16000);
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

// ---------- conversation ----------
async function sendTurn(form, placeholder) {
  emptyState.classList.add('hidden');
  state.busy = true; $('btn-mic').classList.add('busy');
  $('mic-state').textContent = 'Thinking…';
  const pendingUser = el('div', 'msg user pending', placeholder);
  $('chat').appendChild(pendingUser); scrollDown();
  try {
    const data = await api('/api/turn', { method: 'POST', body: form });
    pendingUser.remove();
    renderTurn(data, form.has('audio'));
    updateCost(data.totals);
    speak(data.result.german_reply);
    $('mic-state').textContent = 'Tap to talk';
  } catch (e) {
    pendingUser.remove();
    const err = el('div', 'msg error', e.message); $('chat').appendChild(err); scrollDown();
    $('mic-state').textContent = 'Tap to talk';
  } finally {
    state.busy = false; $('btn-mic').classList.remove('busy');
  }
}

function renderTurn(data, wasVoice) {
  const r = data.result, chat = $('chat');
  const user = el('div', 'msg user');
  user.appendChild(el('span', 'kind', wasVoice ? 'You said' : 'You wrote'));
  user.appendChild(document.createTextNode(data.user_text || '(nothing heard)'));
  chat.appendChild(user);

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
    chat.appendChild(box);
  } else if (data.user_text) {
    chat.appendChild(el('div', 'good-job', '✓ Sounds good'));
  }

  const tutor = el('div', 'msg tutor');
  tutor.appendChild(el('div', 'de', r.german_reply));
  const en = el('div', 'en hidden', r.reply_english);
  tutor.appendChild(en);
  if (r.english_help) tutor.appendChild(el('div', 'help', '💡 ' + r.english_help));
  const tools = el('div', 'tools');
  const bPlay = el('button', '', '🔊 Play'); bPlay.onclick = () => speak(r.german_reply);
  const bSlow = el('button', '', '🐢 Slower'); bSlow.onclick = () => speak(r.german_reply, true);
  const bEn = el('button', '', 'Show English');
  bEn.onclick = () => { en.classList.toggle('hidden'); bEn.textContent = en.classList.contains('hidden') ? 'Show English' : 'Hide English'; };
  tools.append(bPlay, bSlow, bEn);
  tutor.appendChild(tools);
  chat.appendChild(tutor);
  scrollDown();
}

// ---------- speech output ----------
let currentAudio = null;
async function speak(text, slow = false) {
  if (!text) return;
  if (currentAudio) { currentAudio.pause(); currentAudio = null; }
  window.speechSynthesis && speechSynthesis.cancel();
  const st = state.status;
  if (st.tts_engine === 'piper' && st.tts.piper_installed && st.tts.voice_ready) {
    try {
      const res = await fetch('/api/tts', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, slow }),
      });
      if (!res.ok) throw new Error('tts failed');
      const url = URL.createObjectURL(await res.blob());
      currentAudio = new Audio(url);
      currentAudio.onended = () => URL.revokeObjectURL(url);
      await currentAudio.play();
      return;
    } catch (_) { /* fall back to browser voice */ }
  }
  if (!window.speechSynthesis) return;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = 'de-DE'; u.rate = slow ? 0.75 : 1;
  const voice = speechSynthesis.getVoices().find((v) => v.lang && v.lang.startsWith('de'));
  if (voice) u.voice = voice;
  speechSynthesis.speak(u);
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
    // Save the key first so the server can use it.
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
  if (!v.piper_installed) { label.textContent = 'Piper is not installed; using browser voice.'; btn.disabled = true; return; }
  if (v.download.state === 'running') {
    label.textContent = `Downloading… ${Math.round(v.download.progress * 100)}%`; btn.disabled = true;
    setTimeout(refreshVoiceStatus, 800); return;
  }
  btn.disabled = v.voice_ready;
  if (v.voice_ready) label.textContent = '✓ German voice ready';
  else if (v.download.state === 'error') label.textContent = 'Download failed: ' + v.download.error;
  else label.textContent = 'German voice not downloaded yet';
  if (v.voice_ready && state.status && !state.status.tts.voice_ready) refreshStatus();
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
  if (e.code !== 'Space' || spaceDown || e.repeat) return;
  const tag = (document.activeElement && document.activeElement.tagName) || '';
  if (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(tag) || document.querySelector('dialog[open]')) return;
  e.preventDefault(); spaceDown = true; startRecording();
});
document.addEventListener('keyup', (e) => {
  if (e.code !== 'Space' || !spaceDown) return;
  e.preventDefault(); spaceDown = false; stopRecording();
});
$('text-form').addEventListener('submit', (e) => {
  e.preventDefault();
  const text = $('text-input').value.trim();
  if (!text || state.busy) return;
  if (!state.status.configured) { openSettings(); return; }
  $('text-input').value = '';
  const form = new FormData();
  form.append('session_id', state.sessionId);
  form.append('text', text);
  sendTurn(form, text);
});
$('btn-new').addEventListener('click', () => newSession(true));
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

init().catch((e) => toast('Could not start: ' + e.message, 8000));

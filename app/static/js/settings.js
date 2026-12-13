// Settings dialog, status and voice downloads.
import { $, api, postJSON, state, toast } from './core.js';
import { checkUpdate } from './updates.js';

async function refreshStatus() {
  state.status = await api('/api/status');
  $('version').textContent = 'v' + state.status.version;
  $('setup-banner').classList.toggle('hidden', state.status.configured);
}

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

export { refreshStatus, openSettings, saveSettings, loadModels, refreshVoiceStatus, downloadVoice };

// Entry point: startup and event wiring.
import { getHint, sendTurn, startScenario, startTalking, updateHintButton } from './chat.js';
import { $, api, postJSON, state, toast, updateCost } from './core.js';
import { needsReview, renderStartScreen, showStart } from './home.js';
import { openProfile } from './profile.js';
import { stopRecording } from './recorder.js';
import { assessLevel, showReview } from './review.js';
import { downloadVoice, loadModels, openSettings, refreshStatus, saveSettings } from './settings.js';
import { stopSpeaking } from './speech.js';
import { applyUpdate, checkUpdate } from './updates.js';

async function init() {
  await refreshStatus();
  const data = await api('/api/scenarios');
  state.scenarios = data.scenarios; state.lastScenario = data.last; state.profile = data.profile;
  renderStartScreen();
  updateCost();
  if (state.status.update_configured) checkUpdate(false);
}

// ---------- wiring ----------
$('btn-mic').addEventListener('click', () => (state.recording ? stopRecording() : startTalking()));
let spaceDown = false;
document.addEventListener('keydown', (e) => {
  if (e.code !== 'Space' || spaceDown || e.repeat || !state.inSession || $('composer').classList.contains('hidden')) return;
  const tag = (document.activeElement && document.activeElement.tagName) || '';
  if (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(tag) || document.querySelector('dialog[open]')) return;
  e.preventDefault(); spaceDown = true; startTalking();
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
$('btn-level').addEventListener('click', () => startScenario('placement'));
$('btn-new').addEventListener('click', () => (needsReview() ? showReview() : showStart()));
$('btn-finish').addEventListener('click', () => (state.kind === 'placement' ? assessLevel() : showReview()));
$('btn-profile').addEventListener('click', openProfile);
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

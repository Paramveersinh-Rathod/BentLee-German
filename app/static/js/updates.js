// Update banner and in-app update.
import { $, api, postJSON, state } from './core.js';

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

export { checkUpdate, applyUpdate };

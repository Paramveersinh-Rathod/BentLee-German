// End-of-session review, spoken drills and level-check results.
import { startScenario } from './chat.js';
import { $, api, el, postJSON, scrollDown, stat, state, updateCost } from './core.js';
import { refreshProfileSummary, showStart } from './home.js';
import { startRecording, stopRecording } from './recorder.js';
import { speakNow, stopSpeaking } from './speech.js';

async function showReview(after) {
  if (!state.sessionId || state.busy) return;
  stopSpeaking();
  if (state.recording) { state.recording.onDone = async () => {}; await stopRecording(); }
  const box = $('review');
  $('chat').classList.add('hidden'); $('composer').classList.add('hidden');
  box.classList.remove('hidden'); box.innerHTML = '';
  $('btn-finish').classList.add('hidden');
  box.appendChild(el('p', 'muted', 'Reviewing your session…'));
  try {
    const data = await api(`/api/session/${state.sessionId}/review`, { method: 'POST' });
    state.reviewed = true;
    renderReview(data);
    updateCost(data.totals);
  } catch (e) {
    box.innerHTML = '';
    box.appendChild(el('div', 'msg error', e.message));
    const back = el('button', 'btn', 'Back to conversation'); back.onclick = backToChat;
    box.appendChild(back);
  }
}

function backToChat() {
  $('review').classList.add('hidden');
  $('btn-finish').classList.remove('hidden');
  $('chat').classList.remove('hidden'); $('composer').classList.remove('hidden');
  scrollDown();
}

function renderReview(data) {
  const box = $('review'); box.innerHTML = '';
  const r = data.review, st = data.stats;
  box.appendChild(el('h2', '', `${state.scenario ? state.scenario.emoji + ' ' : ''}Session review`));
  const stats = el('div', 'stats');
  stats.append(stat((st.speaking_seconds / 60).toFixed(1) + ' min', 'speaking'),
               stat(String(st.user_turns), 'turns'),
               stat(String(st.corrections), 'corrections'),
               stat(String(data.words.length), 'new words'));
  box.appendChild(stats);
  box.appendChild(el('p', '', r.summary));
  if (r.went_well && r.went_well.length) {
    box.appendChild(el('h3', '', '👏 Went well'));
    const ul = el('ul'); r.went_well.forEach((x) => ul.appendChild(el('li', '', x))); box.appendChild(ul);
  }
  if (data.drills.length) {
    box.appendChild(el('h3', '', '🎯 Practise these: say each one out loud'));
    data.drills.forEach((d) => box.appendChild(renderDrill(d)));
  }
  if (data.words.length) {
    box.appendChild(el('h3', '', '📚 New words'));
    const words = el('div', 'tags');
    for (const w of data.words) {
      const t = el('span', 'word'); t.append(w.english + ' → ', el('b', '', w.german));
      t.onclick = () => speakNow([{ text: w.german, lang: 'de' }]);
      words.appendChild(t);
    }
    box.appendChild(words);
  }
  const actions = el('div', 'review-actions');
  const next = el('button', 'btn primary', 'Start a new chat'); next.onclick = showStart;
  const back = el('button', 'btn ghost', 'Back to conversation'); back.onclick = backToChat;
  actions.append(next, back);
  box.appendChild(actions);
}

function renderDrill(d) {
  const card = el('div', 'drill' + (d.passed ? ' passed' : ''));
  card.appendChild(el('div', 'was', d.wrong));
  card.appendChild(el('div', 'target', d.right));
  card.appendChild(el('div', 'why', d.explanation));
  const row = el('div', 'row');
  const listen = el('button', 'btn small ghost', '🔊 Listen'); listen.type = 'button';
  listen.onclick = () => speakNow([{ text: d.right, lang: 'de' }]);
  const slow = el('button', 'btn small ghost', '🐢'); slow.type = 'button'; slow.title = 'Slower';
  slow.onclick = () => speakNow([{ text: d.right, lang: 'de', slow: true }]);
  const mic = el('button', 'mic-small', '🎤 Say it'); mic.type = 'button';
  const result = el('div', 'result', d.passed ? '✓ Nailed it' : '');
  if (d.passed) result.classList.add('ok');
  const check = async (form) => {
    const spoken = form.has('audio');
    result.className = 'result'; result.textContent = 'Checking…';
    try {
      const res = await api(`/api/drill/${d.id}/check`, { method: 'POST', body: form });
      result.className = 'result ' + (res.check.correct ? 'ok' : 'no');
      result.textContent = (res.check.correct ? '✓ ' : '↻ ') + res.check.feedback
        + (spoken && res.check.heard ? `  (heard: “${res.check.heard}”)` : '');
      if (res.drill.passed) card.classList.add('passed');
      updateCost(res.totals);
    } catch (e) { result.className = 'result no'; result.textContent = e.message; }
  };
  mic.onclick = () => {
    if (state.recording) { stopRecording(); return; }
    startRecording(async (blob) => {
      const form = new FormData(); form.append('audio', blob, 'drill.wav'); await check(form);
    }, mic, null);
  };
  const input = el('input'); input.placeholder = 'or type it'; input.type = 'text';
  input.onkeydown = (e) => {
    if (e.key !== 'Enter' || !input.value.trim()) return;
    e.preventDefault();
    const form = new FormData(); form.append('text', input.value.trim()); check(form);
  };
  row.append(listen, slow, mic, input);
  card.append(row, result);
  return card;
}

async function assessLevel() {
  if (!state.sessionId || state.busy) return;
  stopSpeaking();
  const box = $('review');
  $('chat').classList.add('hidden'); $('composer').classList.add('hidden');
  box.classList.remove('hidden'); box.innerHTML = '';
  $('btn-finish').classList.add('hidden');
  box.appendChild(el('p', 'muted', 'Estimating your level…'));
  try {
    const data = await postJSON('/api/level/assess', { session_id: state.sessionId });
    state.reviewed = true;
    const r = data.result;
    box.innerHTML = '';
    box.appendChild(el('h2', '', '🎯 Your speaking level'));
    box.appendChild(el('div', 'level-big', r.level));
    box.appendChild(el('p', 'muted', `Confidence: ${r.confidence}. This is an estimate, not an official grade.`));
    box.appendChild(el('p', '', r.summary));
    if (r.strengths.length) {
      box.appendChild(el('h3', '', '💪 Strengths'));
      const ul = el('ul'); r.strengths.forEach((x) => ul.appendChild(el('li', '', x))); box.appendChild(ul);
    }
    if (r.to_improve.length) {
      box.appendChild(el('h3', '', '🔧 Work on'));
      const ul = el('ul'); r.to_improve.forEach((x) => ul.appendChild(el('li', '', x))); box.appendChild(ul);
    }
    if (data.history.length > 1) {
      box.appendChild(el('p', 'muted', 'History: ' + data.history.slice().reverse().map((h) => `${h.date} ${h.level}`).join(' → ')));
    }
    box.appendChild(el('p', 'muted', 'The tutor now pitches conversations at this level. Next check in about 3 weeks.'));
    const actions = el('div', 'review-actions');
    const go = el('button', 'btn primary', '▶ Start talking'); go.onclick = () => startScenario(state.lastScenario);
    const home = el('button', 'btn ghost', 'Home'); home.onclick = showStart;
    actions.append(go, home); box.appendChild(actions);
    updateCost(data.totals);
    refreshProfileSummary();
  } catch (e) {
    box.innerHTML = '';
    box.appendChild(el('div', 'msg error', e.message));
    const back = el('button', 'btn', 'Back to the level check'); back.onclick = backToChat;
    box.appendChild(back);
  }
}

export { showReview, backToChat, renderReview, renderDrill, assessLevel };

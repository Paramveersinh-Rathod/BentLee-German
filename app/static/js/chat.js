// Sessions, streamed conversation turns, goal bar and hint ladder.
import { $, add, el, postJSON, scrollDown, state, toast, updateCost } from './core.js';
import { scenarioById } from './home.js';
import { startRecording } from './recorder.js';
import { assessLevel, showReview } from './review.js';
import { openSettings } from './settings.js';
import { enqueue, speakNow } from './speech.js';

// Main mic button / Space key: start a session if needed, then record a turn.
async function startTalking() {
  if (!state.status.configured) { openSettings(); return; }
  if (!state.inSession) { await startScenario(state.lastScenario); return; }
  await startRecording(sendVoiceTurn, $('btn-mic'), $('mic-state'));
}

async function startScenario(id) {
  if (!state.status.configured) { openSettings(); return; }
  const sc = scenarioById(id);
  state.scenario = sc; state.hintLevel = 0; state.inSession = true;
  if (sc.id !== 'placement') state.lastScenario = sc.id;
  state.kind = sc.id === 'placement' ? 'placement' : 'chat';
  state.userTurns = 0; state.reviewed = false; state.placementReady = false;
  updateHintButton();
  $('start').classList.add('hidden'); $('review').classList.add('hidden');
  $('composer').classList.remove('hidden'); $('btn-finish').classList.remove('hidden');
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
  chip.className = 'chip' + (sc.id === 'free' ? ' hidden' : '');
  const fin = $('btn-finish');
  if (sc.id === 'placement') {
    const n = Math.min(state.userTurns, 6);
    chip.textContent = state.placementReady ? '✓ Done' : `Question ${Math.min(n + 1, 6)}/6`;
    if (state.placementReady) chip.classList.add('done'); else chip.classList.add('progress');
    fin.textContent = 'See my level';
    fin.disabled = state.userTurns < 3;
    fin.title = state.userTurns < 3 ? 'Answer at least 3 questions first' : '';
    return;
  }
  fin.textContent = 'Finish & review'; fin.disabled = false; fin.title = '';
  if (status === 'completed') { chip.textContent = '✓ Goal reached'; chip.classList.add('done'); }
  else if (status === 'in_progress') { chip.textContent = 'In progress'; chip.classList.add('progress'); }
  else chip.textContent = 'Not started';
}

async function sendVoiceTurn(blob, seconds) {
  const form = new FormData();
  form.append('session_id', state.sessionId);
  form.append('audio_seconds', seconds.toFixed(2));
  form.append('audio', blob, 'turn.wav');
  await sendTurn(form, '🎤 …');
}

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

  state.userTurns += 1;
  if (data.placement) {
    const wasReady = state.placementReady;
    state.placementReady = data.placement.ready;
    if (data.placement.ready && !wasReady) {
      const msg = add(el('div', 'msg system', '✅ That\'s all 6 questions! '));
      const b = el('button', 'btn small primary', 'See my level'); b.onclick = assessLevel;
      msg.appendChild(b);
    }
  }
  if (state.scenario) {
    setGoal(state.scenario, r.goal_status);
    if (data.goal_just_completed) {
      const msg = add(el('div', 'msg system', '🎉 Goal reached! Keep chatting, or '));
      const b = el('button', 'btn small primary', 'Finish & review'); b.onclick = showReview;
      msg.appendChild(b);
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

export { startTalking, startScenario, setGoal, sendVoiceTurn, sendTurn, readSSE, renderUserPlain, finishTurn, renderTutor, finishTutor, helpPieces, HINT_LABELS, updateHintButton, getHint };

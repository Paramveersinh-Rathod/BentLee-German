// Start screen: level badge, level-check prompt, scenario cards.
import { startScenario } from './chat.js';
import { $, api, daysAgo, el, state, updateCost } from './core.js';
import { openProfile } from './profile.js';
import { stopSpeaking } from './speech.js';

const PLACEMENT = { id: 'placement', emoji: '🎯', title: 'Level check', level: '', goal: 'Answer 6 questions so I can estimate your speaking level' };

function scenarioById(id) {
  if (id === 'placement') return PLACEMENT;
  return state.scenarios.find((s) => s.id === id) || state.scenarios[0];
}

function renderStartScreen() {
  const p = state.profile || {};
  const line = $('level-line'); line.innerHTML = '';
  if (p.level) {
    line.append('Your speaking level: ', el('span', 'badge', p.level), ` · checked ${daysAgo(p.level_checked_at)} · `);
  }
  const link = el('a', '', 'My profile'); link.href = '#'; link.onclick = (e) => { e.preventDefault(); openProfile(); };
  line.append(link);
  $('btn-level').classList.toggle('hidden', !p.level_check_due);
  $('level-cta-text').textContent = p.level ? 'Time for your level check' : 'Find your level first';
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
  $('review').classList.add('hidden');
  $('goal-bar').classList.add('hidden');
  $('composer').classList.remove('hidden');
  refreshProfileSummary().then(renderStartScreen);
  renderStartScreen();
  updateCost();
}

async function refreshProfileSummary() {
  try { const d = await api('/api/scenarios'); state.profile = d.profile; state.lastScenario = d.last; } catch (_) {}
}

function needsReview() {
  return state.inSession && state.kind === 'chat' && state.userTurns >= 2 && !state.reviewed;
}

export { PLACEMENT, scenarioById, renderStartScreen, showStart, refreshProfileSummary, needsReview };

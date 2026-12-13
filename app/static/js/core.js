// Shared helpers and app state.
const $ = (id) => document.getElementById(id);

const state = {
  sessionId: null, scenario: null, status: null, scenarios: [], lastScenario: 'free',
  recording: null, busy: false, update: null, hintLevel: 0, inSession: false,
  profile: null, kind: 'chat', userTurns: 0, reviewed: false, placementReady: false,
};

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

function daysAgo(iso) {
  if (!iso) return '';
  const d = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
  return d <= 0 ? 'today' : d === 1 ? 'yesterday' : `${d} days ago`;
}

async function updateCost(totals) {
  try {
    totals = totals || await api('/api/usage' + (state.sessionId ? `?session_id=${state.sessionId}` : ''));
    $('cost-session').textContent = money(totals.session ? totals.session.cost_usd : 0);
    $('cost-today').textContent = money(totals.today.cost_usd);
    $('cost').title = `All time: ${money(totals.all_time.cost_usd)} · ${totals.all_time.calls} calls`;
  } catch (_) {}
}

function stat(value, label) {
  const d = el('div', 'stat'); d.append(el('b', '', value), el('span', '', label)); return d;
}

export { $, state, api, postJSON, toast, el, money, scrollDown, add, daysAgo, updateCost, stat };

// The My profile dialog.
import { startScenario } from './chat.js';
import { $, api, el, postJSON, stat } from './core.js';

async function openProfile() {
  $('profile-body').innerHTML = '';
  $('profile').showModal();
  try { renderProfile(await api('/api/profile')); }
  catch (e) { $('profile-body').appendChild(el('p', 'msg error', e.message)); }
}

function renderProfile(p) {
  const body = $('profile-body'); body.innerHTML = '';
  const stats = el('div', 'stats');
  stats.append(stat(p.level || '–', 'level'), stat(p.speaking_minutes + ' min', 'speaking'),
               stat(String(p.sessions), 'sessions'), stat(String(p.word_count), 'words'));
  body.appendChild(stats);
  if (p.level_history.length) {
    body.appendChild(el('p', 'muted', 'Level checks: ' + p.level_history.slice().reverse().map((h) => `${h.date} ${h.level}`).join(' → ')));
  }
  const lv = el('button', 'btn small ghost', p.level ? '🎯 Retake level check' : '🎯 Take the level check'); lv.type = 'button';
  lv.style.alignSelf = 'flex-start';
  lv.onclick = () => { $('profile').close(); startScenario('placement'); };
  body.appendChild(lv);

  body.appendChild(el('h3', '', 'Recurring mistakes'));
  if (!p.top_mistakes.length) body.appendChild(el('p', 'muted', 'None yet. Start talking!'));
  const ml = el('div', 'mlist');
  for (const m of p.top_mistakes) {
    const row = el('div');
    row.append(el('b', '', m.label), ' ', el('span', 'n', `${m.count}×`), el('br'),
               el('span', 'n', `“${m.example_wrong}” → “${m.example_right}”`));
    ml.appendChild(row);
  }
  body.appendChild(ml);

  const tagList = (title, items, kind) => {
    body.appendChild(el('h3', '', title));
    if (!items.length) { body.appendChild(el('p', 'muted', 'Nothing yet.')); return; }
    const tags = el('div', 'tags');
    for (const v of items) {
      const t = el('span', 'tag', v);
      const x = el('button', '', '×'); x.type = 'button'; x.title = 'Forget this';
      x.onclick = async () => renderProfile(await postJSON('/api/profile/forget', { kind, value: v }));
      t.appendChild(x); tags.appendChild(t);
    }
    body.appendChild(tags);
  };
  tagList('Interests the tutor knows', p.interests, 'interest');
  tagList('Things the tutor remembers about you', p.notes, 'note');

  body.appendChild(el('h3', '', `Words you've collected (${p.word_count})`));
  if (!p.words.length) body.appendChild(el('p', 'muted', 'Words you look up or are missing appear here.'));
  const wl = el('div', 'wordlist');
  for (const w of p.words) { const d = el('div', '', w.german + ' '); d.appendChild(el('span', '', '· ' + w.english)); wl.appendChild(d); }
  body.appendChild(wl);
}

export { openProfile, renderProfile };

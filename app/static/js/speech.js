// Speech queue: German and English voices (Piper or browser).
import { state } from './core.js';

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

export { stopSpeaking, speakNow, enqueue, playNext, speakPiece };

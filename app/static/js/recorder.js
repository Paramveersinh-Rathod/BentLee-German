// Microphone recording to 16 kHz mono WAV.
import { state, toast } from './core.js';
import { openSettings } from './settings.js';
import { stopSpeaking } from './speech.js';

async function startRecording(onDone, button, stateEl) {
  if (state.recording || state.busy) return;
  if (!state.status.configured) { openSettings(); return; }
  stopSpeaking();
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
  state.recording = { stream, ctx, node, source, chunks, started: performance.now(), onDone, button, stateEl };
  button.classList.add('recording');
  button.setAttribute('aria-label', 'Stop recording');
  if (stateEl) stateEl.textContent = 'Listening… tap again to send';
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
  rec.button.classList.remove('recording');
  rec.button.setAttribute('aria-label', 'Start recording');
  if (seconds < 0.5) { if (rec.stateEl) rec.stateEl.textContent = 'Too short. Hold a bit longer.'; return; }
  const wav = encodeWav(downsample(merge(rec.chunks), rate, 16000), 16000);
  await rec.onDone(new Blob([wav], { type: 'audio/wav' }), seconds);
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

export { startRecording, stopRecording, merge, downsample, encodeWav };

/**
 * voice-input.js
 * ==============
 *
 * Reusable voice dictation for any text input or textarea, in English and
 * Hindi (Devanagari), with Hinglish handled as Hindi.
 *
 *   attachVoiceInput(document.getElementById('likes'), { list: true });
 *
 * Two engines, picked automatically:
 *
 *   1. Web Speech API (`SpeechRecognition`) -- on-device, instant, free, gives
 *      live interim results. Chrome, Edge and Safari have it.
 *   2. MediaRecorder + POST /api/voice/transcribe -- server-side Whisper via
 *      the existing backend route. Used when the Web Speech API is missing
 *      (notably Firefox), and it already handles Hindi and Hinglish.
 *
 * Both need a SECURE CONTEXT: https://, or http:// on localhost / 127.0.0.1.
 * On a plain-HTTP LAN address the browser hides `navigator.mediaDevices`
 * entirely, so we detect that up front and show a clear, actionable reason
 * instead of a dead button.
 *
 * List fields ("Paneer, Oats, Spinach") get extra handling: people naturally
 * say "paneer aur oats aur palak", so spoken conjunctions are converted to
 * commas. See LIST_SEPARATORS.
 */

import { postFileWithData } from './api.js';
import { toast } from './toast.js';

/* ── Language ─────────────────────────────────────────────────────────────
 * One app-wide dictation language, remembered across reloads so a Hindi
 * speaker sets it once. `hinglish` maps to hi-IN: Indian Hindi recognisers
 * handle code-mixed speech far better than en-US does.
 */

const LANG_STORAGE_KEY = 'aiDietitian.voiceLang';

// The coach answers in all of these (backend/services/language_service.py
// detects the script and the model replies in the same language). Browser
// speech recognition support varies by language and device; where a locale
// is not supported the mic says so and typing still works.
export const VOICE_LANGUAGES = [
  { code: 'en-IN', label: 'English (India)', short: 'EN', native: 'English' },
  { code: 'hi-IN', label: 'हिंदी (Hindi)', short: 'हि', native: 'हिंदी' },
  { code: 'mr-IN', label: 'मराठी (Marathi)', short: 'म', native: 'मराठी' },
  { code: 'bn-IN', label: 'বাংলা (Bengali)', short: 'বা', native: 'বাংলা' },
  { code: 'ta-IN', label: 'தமிழ் (Tamil)', short: 'த', native: 'தமிழ்' },
  { code: 'te-IN', label: 'తెలుగు (Telugu)', short: 'తె', native: 'తెలుగు' },
  { code: 'gu-IN', label: 'ગુજરાતી (Gujarati)', short: 'ગુ', native: 'ગુજરાતી' },
  { code: 'kn-IN', label: 'ಕನ್ನಡ (Kannada)', short: 'ಕ', native: 'ಕನ್ನಡ' },
  { code: 'ml-IN', label: 'മലയാളം (Malayalam)', short: 'മ', native: 'മലയാളം' },
  { code: 'pa-IN', label: 'ਪੰਜਾਬੀ (Punjabi)', short: 'ਪੰ', native: 'ਪੰਜਾਬੀ' },
];

export function getVoiceLanguage() {
  try {
    return localStorage.getItem(LANG_STORAGE_KEY) || 'en-IN';
  } catch {
    return 'en-IN';
  }
}

export function setVoiceLanguage(code) {
  try {
    localStorage.setItem(LANG_STORAGE_KEY, code);
  } catch { /* private mode — fall back to the in-memory default */ }
  document.dispatchEvent(new CustomEvent('voicelanguagechange', { detail: { code } }));
}

/** Map a dictation locale onto the backend's language hint. */
function backendLanguageHint(code) {
  return (code || 'en').split('-')[0];
}

/* ── Spoken-list normalisation ───────────────────────────────────────────
 * When a field holds a comma-separated list, people speak conjunctions rather
 * than punctuation. Converting them keeps the field parseable without making
 * the user say the word "comma".
 */

const LIST_SEPARATORS = [
  // English
  /\s+\band\b\s+/gi,
  /\s*\bcomma\b\s*/gi,
  /\s*\bnext\b\s+/gi,
  // Hindi (Devanagari) — "aur" = and, "phir" = then
  /\s+और\s+/g,
  /\s+फिर\s+/g,
  // Romanised Hindi, as produced by Whisper on Hinglish speech
  /\s+\baur\b\s+/gi,
  /\s+\bphir\b\s+/gi,
];

function normaliseSpokenList(text) {
  let out = text;
  for (const rx of LIST_SEPARATORS) out = out.replace(rx, ', ');
  return out
    .replace(/\s*,\s*/g, ', ')     // tidy spacing around commas
    .replace(/(,\s*)+/g, ', ')     // collapse repeats
    .replace(/^[,\s]+|[,\s]+$/g, '');
}

/** Speech recognisers often end a phrase with a full stop; lists don't want it. */
function stripTerminalPunctuation(text) {
  return text.replace(/[.।]\s*$/, '');
}

/* ── Capability detection ─────────────────────────────────────────────── */

const SpeechRecognitionCtor =
  typeof window !== 'undefined' &&
  (window.SpeechRecognition || window.webkitSpeechRecognition);

let cachedSupport = null;

export function detectVoiceSupport() {
  if (cachedSupport) return cachedSupport;

  const origin = (typeof window !== 'undefined' && window.location.origin) || 'this address';

  if (typeof window === 'undefined' || !window.isSecureContext) {
    cachedSupport = {
      mode: 'none',
      short: 'Microphone needs a secure connection',
      reason:
        `Browsers only allow microphone access over https://, or over http:// on ` +
        `localhost. You are on ${origin}. Open the app at ` +
        `http://localhost:8501 to use voice. You can still type normally.`,
    };
    return cachedSupport;
  }

  if (SpeechRecognitionCtor) {
    cachedSupport = { mode: 'speech', short: '', reason: '' };
    return cachedSupport;
  }

  const hasGetUserMedia = !!(
    navigator.mediaDevices && typeof navigator.mediaDevices.getUserMedia === 'function'
  );

  if (hasGetUserMedia && typeof window.MediaRecorder === 'function') {
    cachedSupport = { mode: 'recorder', short: '', reason: '' };
  } else if (hasGetUserMedia) {
    cachedSupport = {
      mode: 'none',
      short: 'Recording not supported',
      reason: 'This browser can reach the microphone but cannot record. Try Chrome, Edge or Firefox.',
    };
  } else {
    cachedSupport = {
      mode: 'none',
      short: 'Microphone unavailable',
      reason: 'This browser exposes no microphone API. Try a recent Chrome, Edge, Firefox or Safari.',
    };
  }
  return cachedSupport;
}

export function explainMicError(err) {
  const name = (err && err.name) || '';
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'Microphone permission was denied. Allow it for this site from the icon in your address bar, then try again.';
  }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
    return 'No microphone was found on this device.';
  }
  if (name === 'NotReadableError' || name === 'TrackStartError') {
    return 'Your microphone is being used by another application.';
  }
  return `Could not start recording${name ? ` (${name})` : ''}. You can type instead.`;
}

/* ── Single-session recogniser ────────────────────────────────────────────
 * Only one field may listen at a time. Starting a new one stops the old one,
 * which avoids two recognisers fighting over the microphone.
 */

let activeSession = null;

function stopActiveSession() {
  if (activeSession && typeof activeSession.stop === 'function') {
    try { activeSession.stop(); } catch { /* already stopped */ }
  }
  activeSession = null;
}

/* ── Public API ───────────────────────────────────────────────────────── */

/**
 * Attach a microphone button to a text input or textarea.
 *
 * @param {HTMLInputElement|HTMLTextAreaElement} field
 * @param {object}  [options]
 * @param {boolean} [options.list=false]     Treat the value as a comma list.
 * @param {boolean} [options.replace=false]  Overwrite instead of appending.
 * @param {string}  [options.hint]           Extra text for the button tooltip.
 * @param {Function}[options.onFinal]        Called with the final transcript.
 * @returns {HTMLElement|null} the button, or null if voice is unavailable.
 */
export function attachVoiceInput(field, options = {}) {
  if (!field) return null;
  if (field.dataset.voiceAttached === 'true') return null;
  field.dataset.voiceAttached = 'true';

  const { list = false, replace = false, hint = '', onFinal } = options;
  const support = detectVoiceSupport();

  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'voice-btn';
  button.setAttribute('aria-label', 'Dictate this field');
  button.innerHTML = '<span class="voice-btn-icon" aria-hidden="true">🎙️</span>';

  // Wrap the field so the button can sit inside its right edge.
  const wrap = document.createElement('div');
  wrap.className = 'voice-field-wrap';
  field.parentNode.insertBefore(wrap, field);
  wrap.appendChild(field);
  wrap.appendChild(button);

  if (support.mode === 'none') {
    button.classList.add('is-unavailable');
    button.title = support.reason;
    button.innerHTML = '<span class="voice-btn-icon" aria-hidden="true">🔇</span>';
    button.addEventListener('click', () => {
      toast.warning(support.reason, { title: support.short, dedupeKey: 'voice-unavailable' });
    });
    return button;
  }

  button.title = hint || 'Click and speak. Click again to stop.';

  const status = document.createElement('div');
  status.className = 'voice-status';
  status.hidden = true;
  wrap.appendChild(status);

  let listening = false;

  function setListening(on, message) {
    listening = on;
    button.classList.toggle('is-listening', on);
    button.innerHTML = `<span class="voice-btn-icon" aria-hidden="true">${on ? '⏹️' : '🎙️'}</span>`;
    status.hidden = !message;
    status.textContent = message || '';
    if (!on) status.classList.remove('is-interim');
  }

  function commit(text, { interim = false } = {}) {
    let clean = text.trim();
    if (!clean) return;
    if (list) clean = normaliseSpokenList(stripTerminalPunctuation(clean));

    const base = replace ? '' : (field.dataset.voiceBase ?? field.value);
    let next;
    if (!base) {
      next = clean;
    } else if (list) {
      next = `${base.replace(/[,\s]+$/, '')}, ${clean}`;
    } else {
      next = `${base.replace(/\s+$/, '')} ${clean}`;
    }

    field.value = next;
    status.classList.toggle('is-interim', interim);
    if (!interim) {
      field.dataset.voiceBase = next;
      field.dispatchEvent(new Event('input', { bubbles: true }));
      field.dispatchEvent(new Event('change', { bubbles: true }));
      if (typeof onFinal === 'function') onFinal(clean, field);
    }
  }

  async function start() {
    stopActiveSession();
    field.dataset.voiceBase = field.value;

    if (support.mode === 'speech') {
      startWebSpeech();
    } else {
      await startRecorder();
    }
  }

  function startWebSpeech() {
    const recognition = new SpeechRecognitionCtor();
    recognition.lang = getVoiceLanguage();
    recognition.continuous = true;
    recognition.interimResults = true;

    let finalText = '';

    recognition.onstart = () => setListening(true, 'Listening… सुन रहे हैं…');

    recognition.onresult = (event) => {
      let interim = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const chunk = event.results[i][0].transcript;
        if (event.results[i].isFinal) finalText += chunk;
        else interim += chunk;
      }
      commit(finalText + interim, { interim: !!interim });
      if (interim) status.textContent = `“${interim.trim()}”`;
    };

    recognition.onerror = (event) => {
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        toast.warning(
          'Microphone permission was denied. Allow it for this site to use voice input.',
          { title: 'Microphone blocked', dedupeKey: 'mic-denied' }
        );
      } else if (event.error === 'no-speech') {
        toast.info('Nothing was heard — try speaking again, a little closer to the mic.', {
          dedupeKey: 'no-speech',
        });
      } else if (event.error !== 'aborted') {
        toast.warning(`Voice input stopped: ${event.error}`, { dedupeKey: 'mic-error' });
      }
      activeSession = null;
      setListening(false);
    };

    recognition.onend = () => {
      if (finalText) commit(finalText, { interim: false });
      activeSession = null;
      setListening(false);
    };

    activeSession = recognition;
    recognition.start();
  }

  async function startRecorder() {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      toast.warning(explainMicError(err), { title: 'Microphone', dedupeKey: 'mic-denied' });
      setListening(false);
      return;
    }

    const preferred = [
      'audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4',
    ];
    const mimeType = preferred.find(
      (t) => window.MediaRecorder.isTypeSupported && window.MediaRecorder.isTypeSupported(t)
    );

    const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    const chunks = [];

    recorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };

    recorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());   // always release the mic
      const type = recorder.mimeType || 'audio/webm';
      const ext = type.includes('ogg') ? 'ogg' : type.includes('mp4') ? 'm4a' : 'webm';
      const blob = new Blob(chunks, { type });

      activeSession = null;
      if (!blob.size) {
        setListening(false);
        toast.info('No audio captured — hold the button a little longer.');
        return;
      }

      setListening(true, 'Transcribing… लिखा जा रहा है…');
      const file = new File([blob], `voice.${ext}`, { type });
      const resp = await postFileWithData(
        '/api/voice/transcribe', file, 'file',
        { source_language: backendLanguageHint(getVoiceLanguage()) }
      );
      setListening(false);

      if (resp && resp.transcript) commit(resp.transcript, { interim: false });
      else if (resp) toast.info('The audio came back empty — try recording again.');
    };

    activeSession = { stop: () => recorder.state !== 'inactive' && recorder.stop() };
    recorder.start();
    setListening(true, 'Recording… click again to stop');
  }

  button.addEventListener('click', async (e) => {
    e.preventDefault();
    if (listening) {
      stopActiveSession();
      setListening(false);
      return;
    }
    try {
      await start();
    } catch (err) {
      toast.warning(explainMicError(err), { title: 'Microphone', dedupeKey: 'mic-error' });
      setListening(false);
    }
  });

  return button;
}

/**
 * Attach voice to many fields at once.
 * @param {Array<[string, object]>} entries [elementId, options] pairs.
 */
export function attachVoiceInputs(entries) {
  for (const [id, opts] of entries) {
    const el = document.getElementById(id);
    if (el) attachVoiceInput(el, opts || {});
  }
}

/**
 * Render the shared dictation-language picker.
 * Placed once per step; changing it affects every mic on the page.
 */
export function renderVoiceLanguagePicker({ compact = false } = {}) {
  const support = detectVoiceSupport();
  const wrap = document.createElement('div');
  wrap.className = `voice-lang-picker${compact ? ' compact' : ''}`;

  const current = getVoiceLanguage();
  wrap.innerHTML = `
    <span class="voice-lang-label">🎙️ ${compact ? '' : 'Speak in / बोलें'}</span>
    <div class="voice-lang-options" role="radiogroup" aria-label="Dictation language">
      ${VOICE_LANGUAGES.map((l) => `
        <button type="button" role="radio"
                aria-checked="${l.code === current}"
                class="voice-lang-option${l.code === current ? ' active' : ''}"
                data-code="${l.code}">${compact ? l.short : l.native}</button>
      `).join('')}
    </div>
  `;

  wrap.querySelectorAll('.voice-lang-option').forEach((btn) => {
    btn.addEventListener('click', () => {
      setVoiceLanguage(btn.dataset.code);
      wrap.querySelectorAll('.voice-lang-option').forEach((b) => {
        const on = b.dataset.code === btn.dataset.code;
        b.classList.toggle('active', on);
        b.setAttribute('aria-checked', String(on));
      });
    });
  });

  if (support.mode === 'none') {
    const note = document.createElement('span');
    note.className = 'voice-lang-note';
    note.textContent = support.short;
    note.title = support.reason;
    wrap.appendChild(note);
  }

  return wrap;
}

/* ── Speech synthesis ─────────────────────────────────────────────────── */

/**
 * Speak text, choosing an Indian voice where one exists.
 * Markdown is stripped so the synthesiser doesn't read asterisks aloud.
 */
export function speak(text, { lang, onEnd, rate = 0.98 } = {}) {
  if (typeof window === 'undefined' || !window.speechSynthesis) return null;
  window.speechSynthesis.cancel();

  const clean = String(text)
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/\*\*|__/g, '')
    .replace(/[*_#`>]/g, '')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/^\s*[-•]\s+/gm, '')
    .replace(/\s{2,}/g, ' ')
    .trim();
  if (!clean) return null;

  const target = lang || getVoiceLanguage();
  const utterance = new SpeechSynthesisUtterance(clean);
  utterance.lang = target;
  utterance.rate = rate;

  const voices = window.speechSynthesis.getVoices() || [];
  const prefix = target.split('-')[0];
  utterance.voice =
    voices.find((v) => v.lang === target) ||
    voices.find((v) => v.lang && v.lang.startsWith(`${prefix}-IN`)) ||
    voices.find((v) => v.lang && v.lang.startsWith(prefix)) ||
    null;

  if (typeof onEnd === 'function') {
    utterance.onend = onEnd;
    utterance.onerror = onEnd;
  }
  window.speechSynthesis.speak(utterance);
  return utterance;
}

export function stopSpeaking() {
  if (typeof window !== 'undefined' && window.speechSynthesis) {
    window.speechSynthesis.cancel();
  }
}

/**
 * Chrome populates `getVoices()` asynchronously. Warming it early means the
 * first utterance already has the right Hindi voice available.
 */
export function warmUpVoices() {
  if (typeof window === 'undefined' || !window.speechSynthesis) return;
  window.speechSynthesis.getVoices();
  window.speechSynthesis.addEventListener?.('voiceschanged', () => {
    window.speechSynthesis.getVoices();
  }, { once: true });
}

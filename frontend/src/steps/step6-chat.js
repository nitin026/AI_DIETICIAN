// src/steps/step6-chat.js
//
// AI Nutrition Coach with a proper voice bot.
//
// What changed from the previous version:
//   * HANDS-FREE MODE. Speak, pause, and the message sends itself; the reply
//     is spoken back and the mic reopens. That is the difference between
//     "dictation" and a voice bot, and it matters most for the users who need
//     it: older patients, and anyone cooking with wet hands.
//   * BARGE-IN. Speaking while the coach is talking cuts it off, the way a
//     real conversation works, instead of forcing you to wait.
//   * END-OF-SPEECH DETECTION. A short silence timer decides when you have
//     finished a sentence, so you never hunt for a stop button.
//   * LANGUAGE COUPLING. The dictation language, the reply language and the
//     text-to-speech voice are one setting, so choosing हिंदी actually gives
//     you a Hindi conversation rather than Hindi input and English output.
//   * The reply is spoken in the language it was written in, detected
//     server-side, so a Hindi answer is never read out by an English voice.

import { getJSON, postJSON, postFileWithData, postStream, escapeHtml, toast } from '../api.js';
import { renderMarkdown } from '../markdown.js';
import { state } from '../state.js';
import { emptyState, errorState } from '../ui.js';
import { t } from '../i18n.js';
import {
  detectVoiceSupport, explainMicError, getVoiceLanguage, setVoiceLanguage,
  speak, stopSpeaking, warmUpVoices,
} from '../voice-input.js';

const QUICK_PROMPTS = {
  en: [
    'What can I eat instead of paneer?',
    'How do I cut down salt without losing taste?',
    'Suggest a high-protein vegetarian breakfast',
    'Why is my iron target so high?',
    'Make tomorrow\u2019s lunch lighter',
    'Which foods raise my haemoglobin?',
  ],
  hi: [
    'पनीर की जगह क्या खा सकते हैं?',
    'स्वाद बनाए रखते हुए नमक कैसे कम करें?',
    'ज़्यादा प्रोटीन वाला शाकाहारी नाश्ता बताइए',
    'मेरा आयरन लक्ष्य इतना ज़्यादा क्यों है?',
    'कल का लंच हल्का कर दीजिए',
    'हीमोग्लोबिन बढ़ाने वाले खाने कौन से हैं?',
  ],
};

/** Silence, in ms, after which a spoken sentence is treated as finished. */
const END_OF_SPEECH_MS = 1400;

export function renderChat(root) {
  warmUpVoices();

  const isHindi = getVoiceLanguage().startsWith('hi');
  const prompts = isHindi ? QUICK_PROMPTS.hi : QUICK_PROMPTS.en;

  const wrapper = document.createElement('div');
  wrapper.innerHTML = `
    <h2 class="step-header">💬 ${escapeHtml(t('chat.title'))}</h2>
    <p class="step-description">${escapeHtml(t('chat.description'))}</p>

    <div class="section-card chat-toolbar-card">
      <div class="chat-toolbar">
        <div class="chat-toolbar-group">
          <span class="toolbar-label">🌐 ${escapeHtml(t('chat.language'))}</span>
          <div class="seg-control" id="chatLangControl" role="radiogroup" aria-label="Conversation language">
            <button type="button" role="radio" class="seg-btn${!isHindi ? ' active' : ''}"
                    data-code="en-IN" aria-checked="${!isHindi}">English</button>
            <button type="button" role="radio" class="seg-btn${isHindi ? ' active' : ''}"
                    data-code="hi-IN" aria-checked="${isHindi}">हिंदी</button>
          </div>
        </div>

        <div class="chat-toolbar-group">
          <label class="switch-label">
            <input type="checkbox" id="handsFreeToggle" />
            <span>🔁 ${escapeHtml(t('chat.handsFree'))}</span>
          </label>
          <label class="switch-label">
            <input type="checkbox" id="ttsToggle" ${state.ttsEnabled ? 'checked' : ''} />
            <span>🔊 ${escapeHtml(t('chat.autoSpeak'))}</span>
          </label>
        </div>
      </div>
      <div id="voiceStatusBar" class="voice-status-bar" hidden></div>
    </div>

    <div class="section-card" style="padding:1rem;">
      <p class="toolbar-label" style="margin-bottom:0.5rem;">💡 ${escapeHtml(t('chat.quickQuestions'))}</p>
      <div id="quickPromptChips" class="suggest-chips">
        ${prompts.map((p) => `<button type="button" class="suggest-chip prompt-chip">${escapeHtml(p)}</button>`).join('')}
      </div>
    </div>

    <div class="section-card chat-container" style="padding:0;">
      <div class="chat-messages" id="chatMessages" aria-live="polite"></div>

      <div id="attachmentPreview" class="attachment-preview" hidden>
        <span>📎 <strong id="attachedFileName"></strong></span>
        <button class="btn btn-secondary btn-sm" id="removeAttachmentBtn">Remove</button>
      </div>

      <div class="chat-input-bar">
        <label for="chatAttachFile" class="icon-btn" title="Attach a photo of a meal or a report">
          📎<input type="file" id="chatAttachFile" accept="image/*,.pdf" hidden />
        </label>

        <button class="icon-btn mic-btn" id="voiceRecordBtn"
                title="Tap to speak" aria-label="Speak your question">🎙️</button>

        <input type="text" id="chatInput" placeholder="${escapeHtml(t('chat.placeholder'))}"
               autocomplete="off" />

        <button class="btn btn-primary" id="chatSendBtn">${escapeHtml(t('chat.send'))} →</button>
      </div>

      <div class="chat-speak-row">
        <button class="btn btn-secondary btn-sm" id="speakLastBtn">🗣️ ${escapeHtml(t('chat.readLast'))}</button>
        <button class="btn btn-secondary btn-sm" id="stopSpeakBtn">🛑 ${escapeHtml(t('chat.stop'))}</button>
      </div>
    </div>

    <div id="chatSuggestions" style="margin-top:1rem;"></div>

    <div class="section-card" style="margin-top:1rem;display:flex;align-items:center;gap:0.75rem;flex-wrap:wrap;">
      <span style="flex:1;min-width:200px;">Prefer a person? A dietitian from the clinic team can review your plan or answer this.</span>
      <button type="button" class="btn btn-secondary btn-sm" id="askDietitianBtn">👩‍⚕️ Ask a dietitian</button>
    </div>
  `;
  root.appendChild(wrapper);

  const messagesDiv = document.getElementById('chatMessages');
  const chatInput = document.getElementById('chatInput');
  const sendBtn = document.getElementById('chatSendBtn');
  const fileInput = document.getElementById('chatAttachFile');
  const previewDiv = document.getElementById('attachmentPreview');
  const previewName = document.getElementById('attachedFileName');
  const removeAttachBtn = document.getElementById('removeAttachmentBtn');
  const voiceBtn = document.getElementById('voiceRecordBtn');
  const ttsToggle = document.getElementById('ttsToggle');
  const handsFreeToggle = document.getElementById('handsFreeToggle');
  const statusBar = document.getElementById('voiceStatusBar');
  const langControl = document.getElementById('chatLangControl');

  let attachedFile = null;
  let handsFree = false;
  let busy = false;

  const support = detectVoiceSupport();
  const SpeechRecognitionCtor = window.SpeechRecognition || window.webkitSpeechRecognition;

  /* ── Status bar ──────────────────────────────────────────────────── */

  function setStatus(text, kind = 'info') {
    if (!text) { statusBar.hidden = true; statusBar.textContent = ''; return; }
    statusBar.hidden = false;
    statusBar.className = `voice-status-bar ${kind}`;
    statusBar.textContent = text;
  }

  /* ── Language ────────────────────────────────────────────────────── */

  langControl.addEventListener('click', (e) => {
    const btn = e.target.closest('.seg-btn');
    if (!btn) return;
    setVoiceLanguage(btn.dataset.code);
    langControl.querySelectorAll('.seg-btn').forEach((b) => {
      const on = b === btn;
      b.classList.toggle('active', on);
      b.setAttribute('aria-checked', String(on));
    });
    // Re-render so the quick prompts and placeholder follow the language.
    root.innerHTML = '';
    renderChat(root);
  });

  /** BCP-47 tag for the current conversation. */
  const currentLocale = () => getVoiceLanguage();
  /** Short code the backend expects in `preferred_language`. */
  const currentLangCode = () => (currentLocale().startsWith('hi') ? 'hi' : 'en');

  /* ── Text to speech ──────────────────────────────────────────────── */

  ttsToggle.addEventListener('change', (e) => { state.ttsEnabled = e.target.checked; });

  document.getElementById('speakLastBtn').addEventListener('click', () => {
    const last = [...state.chatMessages].reverse().find((m) => m.role === 'assistant');
    if (last) speakReply(last.content, last.lang);
  });
  document.getElementById('stopSpeakBtn').addEventListener('click', () => {
    stopSpeaking();
    setStatus('');
  });

  function speakReply(text, replyLang) {
    // Speak in the language the reply was actually written in. A Hindi answer
    // read by an English voice is unintelligible, which is exactly what the
    // previous version did.
    const locale = replyLang === 'hi' ? 'hi-IN'
      : replyLang === 'en' ? 'en-IN'
      : currentLocale();
    setStatus(t('chat.speaking'), 'speaking');
    speak(text, {
      lang: locale,
      onEnd: () => {
        setStatus('');
        if (handsFree && !busy) startListening({ auto: true });
      },
    });
  }

  /* ── Speech recognition ──────────────────────────────────────────── */

  let recognition = null;
  let listening = false;
  let silenceTimer = null;
  let transcriptSoFar = '';

  function setMicState(on) {
    listening = on;
    voiceBtn.textContent = on ? '⏹️' : '🎙️';
    voiceBtn.classList.toggle('is-listening', on);
  }

  function clearSilenceTimer() {
    if (silenceTimer) { clearTimeout(silenceTimer); silenceTimer = null; }
  }

  function armSilenceTimer() {
    clearSilenceTimer();
    silenceTimer = setTimeout(() => {
      // A pause this long means the sentence is finished.
      if (transcriptSoFar.trim()) stopListening({ thenSend: true });
    }, END_OF_SPEECH_MS);
  }

  function startListening({ auto = false } = {}) {
    if (listening || busy) return;

    if (support.mode === 'none') {
      toast.warning(support.reason, { title: support.short, dedupeKey: 'voice-unavailable' });
      return;
    }
    if (support.mode !== 'speech') { startRecorderFallback(); return; }

    stopSpeaking();                       // barge-in: user speech wins
    transcriptSoFar = '';
    recognition = new SpeechRecognitionCtor();
    recognition.lang = currentLocale();
    recognition.continuous = true;
    recognition.interimResults = true;

    recognition.onstart = () => {
      setMicState(true);
      setStatus(handsFree ? t('chat.handsFreeOn') : t('chat.listening'), 'listening');
    };

    recognition.onresult = (event) => {
      let interim = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const chunk = event.results[i][0].transcript;
        if (event.results[i].isFinal) transcriptSoFar += chunk;
        else interim += chunk;
      }
      chatInput.value = (transcriptSoFar + interim).trim();
      if (handsFree) armSilenceTimer();
    };

    recognition.onerror = (event) => {
      clearSilenceTimer();
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        handsFree = false;
        handsFreeToggle.checked = false;
        toast.warning(
          'Microphone permission was denied. Allow it for this site to talk to your coach.',
          { title: 'Microphone blocked', dedupeKey: 'mic-denied' }
        );
      } else if (event.error === 'no-speech') {
        // Common and harmless in hands-free; just reopen the mic quietly.
        if (!auto) toast.info('Nothing heard — try again.', { dedupeKey: 'no-speech' });
      } else if (event.error !== 'aborted') {
        toast.warning(`Voice input stopped: ${event.error}`, { dedupeKey: 'mic-error' });
      }
      recognition = null;
      setMicState(false);
      setStatus('');
      if (handsFree && event.error === 'no-speech' && !busy) {
        setTimeout(() => startListening({ auto: true }), 400);
      }
    };

    recognition.onend = () => {
      clearSilenceTimer();
      recognition = null;
      setMicState(false);
      if (!handsFree) setStatus('');
      if (pendingSend) { pendingSend = false; sendMessage(); }
    };

    try {
      recognition.start();
    } catch (err) {
      setMicState(false);
      toast.warning(explainMicError(err), { title: 'Microphone', dedupeKey: 'mic-error' });
    }
  }

  let pendingSend = false;

  function stopListening({ thenSend = false } = {}) {
    clearSilenceTimer();
    pendingSend = thenSend;
    if (recognition) {
      try { recognition.stop(); } catch { /* already stopping */ }
    } else {
      setMicState(false);
      if (thenSend) sendMessage();
    }
  }

  /** Firefox and other browsers without SpeechRecognition: record, then transcribe. */
  async function startRecorderFallback() {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      toast.warning(explainMicError(err), { title: 'Microphone', dedupeKey: 'mic-denied' });
      return;
    }
    const preferred = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
    const mimeType = preferred.find(
      (t2) => window.MediaRecorder.isTypeSupported && window.MediaRecorder.isTypeSupported(t2)
    );
    const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    const chunks = [];
    recorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };

    recorder.onstop = async () => {
      stream.getTracks().forEach((tr) => tr.stop());
      setMicState(false);
      const type = recorder.mimeType || 'audio/webm';
      const ext = type.includes('ogg') ? 'ogg' : type.includes('mp4') ? 'm4a' : 'webm';
      const blob = new Blob(chunks, { type });
      if (!blob.size) { setStatus(''); return; }

      setStatus('Transcribing…', 'listening');
      const file = new File([blob], `voice.${ext}`, { type });
      const resp = await postFileWithData('/api/voice/transcribe', file, 'file',
        { source_language: currentLangCode() });
      setStatus('');
      if (resp && resp.transcript) {
        chatInput.value = resp.transcript;
        if (handsFree) sendMessage();
      }
    };

    activeRecorder = recorder;
    recorder.start();
    setMicState(true);
    setStatus('Recording… tap the mic again to stop', 'listening');
  }

  let activeRecorder = null;

  voiceBtn.addEventListener('click', () => {
    if (listening) {
      if (activeRecorder && activeRecorder.state !== 'inactive') {
        activeRecorder.stop();
        activeRecorder = null;
      } else {
        stopListening({ thenSend: handsFree });
      }
      return;
    }
    startListening();
  });

  if (support.mode === 'none') {
    voiceBtn.classList.add('is-unavailable');
    voiceBtn.title = support.reason;
    voiceBtn.textContent = '🔇';
    handsFreeToggle.disabled = true;
    setStatus(`${support.short} — ${support.reason}`, 'warn');
  }

  handsFreeToggle.addEventListener('change', (e) => {
    handsFree = e.target.checked;
    if (handsFree) {
      state.ttsEnabled = true;
      ttsToggle.checked = true;   // hands-free without spoken replies is useless
      startListening({ auto: true });
    } else {
      stopListening();
      setStatus('');
    }
  });

  /* ── Attachments ─────────────────────────────────────────────────── */

  fileInput.addEventListener('change', () => {
    if (!fileInput.files.length) return;
    attachedFile = fileInput.files[0];
    previewName.textContent = attachedFile.name;
    previewDiv.hidden = false;
  });
  removeAttachBtn.addEventListener('click', clearAttachment);

  function clearAttachment() {
    attachedFile = null;
    fileInput.value = '';
    previewDiv.hidden = true;
  }

  /* ── Quick prompts ───────────────────────────────────────────────── */

  wrapper.querySelectorAll('.prompt-chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      chatInput.value = chip.textContent;
      chatInput.focus();
    });
  });

  /* ── Sending ─────────────────────────────────────────────────────── */

  sendBtn.addEventListener('click', () => sendMessage());
  chatInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); }
  });

  loadHistory().then(renderHistory);

  /**
   * Chat lived only in memory, so a reload lost the conversation. The last
   * messages are fetched from the server once per page load.
   */
  async function loadHistory() {
    if (state.chatMessages.length || state._chatHistoryLoaded || !state.userId) return;
    state._chatHistoryLoaded = true;
    const resp = await getJSON(`/chat/history/${encodeURIComponent(state.userId)}?limit=40`, { silent: true });
    (resp?.messages || []).forEach((m) => {
      if (m.role === 'user' || m.role === 'assistant') {
        state.chatMessages.push({ role: m.role, content: m.content });
      }
    });
  }

  function sourcesHtml(sources) {
    if (!Array.isArray(sources) || !sources.length) return '';
    const items = sources.map((src) => `<li>[${Number(src.ref) || ''}] ${escapeHtml(src.doc || '')}${
      src.page ? `, page ${escapeHtml(String(src.page))}` : ''}</li>`).join('');
    return `<details class="chat-sources"><summary>Sources</summary><ul>${items}</ul></details>`;
  }

  function renderHistory() {
    messagesDiv.innerHTML = '';
    if (state.chatMessages.length === 0) {
      state.chatMessages.push({
        role: 'assistant',
        content: t('chat.greeting'),
        lang: currentLangCode(),
      });
    }
    state.chatMessages.forEach((msg) => {
      const bubble = document.createElement('div');
      bubble.className = `chat-bubble ${msg.role === 'user' ? 'user' : 'assistant'}${msg.redFlag ? ' red-flag' : ''}`;
      if (msg.redFlag) bubble.setAttribute('role', 'alert');
      // The assistant writes Markdown. Rendering it as escaped text with <br>
      // showed the reader literal asterisks and hyphens — including on the
      // "**Health warning:**" line the backend prepends, which is the one line
      // in the conversation that most needs to look like a warning.
      // renderMarkdown escapes before it does anything else, so a user's own
      // turn goes through the same path safely.
      bubble.innerHTML = renderMarkdown(msg.content) + sourcesHtml(msg.sources);
      messagesDiv.appendChild(bubble);
    });
    messagesDiv.scrollTop = messagesDiv.scrollHeight;
  }

  async function sendMessage() {
    const text = chatInput.value.trim();
    if ((!text && !attachedFile) || busy) return;

    busy = true;
    stopSpeaking();

    const userMsg = attachedFile
      ? (text ? `[${attachedFile.name}] ${text}` : `[${attachedFile.name}]`)
      : text;
    state.chatMessages.push({ role: 'user', content: userMsg });
    renderHistory();
    chatInput.value = '';

    const typing = document.createElement('div');
    typing.className = 'chat-bubble assistant';
    typing.innerHTML = `<span class="spinner" style="width:12px;height:12px;"></span> ${escapeHtml(t('chat.thinking'))}`;
    messagesDiv.appendChild(typing);
    messagesDiv.scrollTop = messagesDiv.scrollHeight;

    let query = text;
    if (attachedFile) {
      try {
        const attachResp = await postFileWithData('/api/chat-image', attachedFile, 'file', {});
        if (attachResp && attachResp.summary) {
          query = `[Attached file summary: ${attachResp.summary}] ${text}`;
        }
      } catch (err) {
        console.error('Attachment analysis failed:', err);
      } finally {
        clearAttachment();
      }
    }

    // Streamed: text appears as the model writes it. /chat returned nothing
    // until the whole answer existed, a long blank wait on a slow connection.
    // Targets are no longer sent; the server computes them from the profile.
    const reply = { role: 'assistant', content: '', lang: currentLangCode(), sources: [] };
    let meta = {};
    let started = false;
    const ok = await postStream('/chat/stream', {
      user_id: state.userId,
      message: query || 'Describe the attached file.',
      preferred_language: currentLangCode(),
      health_profile: nonEmpty(state.healthProfile),
      preference_profile: nonEmpty(state.preferenceProfile),
      meal_plan: state.mealPlanResponse || null,
      grocery_list: state.groceryResponse || null,
    }, (event, data) => {
      if (event === 'meta') {
        meta = data;
        reply.redFlag = Boolean(data.red_flag);
        if (data.detected_language) reply.lang = data.detected_language;
        return;
      }
      if (event === 'delta' || event === 'replace') {
        if (!started) { typing.remove(); state.chatMessages.push(reply); started = true; }
        // `replace` means the server edited the answer after checking it
        // (e.g. removed a medicine-dose instruction); show the stored text.
        reply.content = event === 'replace' ? data.text : reply.content + (data.text || '');
        renderHistory();
      } else if (event === 'done') {
        reply.sources = data.sources || [];
        renderHistory();
      } else if (event === 'error' && !started) {
        reply.content = data.message || 'Something went wrong.';
      }
    });
    typing.remove();
    if (!started) {
      state.chatMessages.push({
        role: 'assistant',
        content: reply.content || 'Sorry, the coach could not answer just now. Please try again.',
      });
      renderHistory();
      busy = false;
      return;
    }
    renderSuggestions({ warnings: meta.warnings || [], suggested_actions: [] });
    busy = false;
    if (ok && (state.ttsEnabled || handsFree)) speakReply(reply.content, reply.lang);
  }

  function renderSuggestions(resp) {
    const sugDiv = document.getElementById('chatSuggestions');
    sugDiv.innerHTML = '';
    const warnings = resp.warnings || [];
    const actions = resp.suggested_actions || [];
    if (!warnings.length && !actions.length) return;

    const card = document.createElement('div');
    card.className = 'section-card';
    card.innerHTML = '<h3>⚠️ Guidance & next steps</h3>';
    warnings.forEach((w) => {
      card.innerHTML += `<div class="alert alert-warning">${escapeHtml(w)}</div>`;
    });

    if (actions.length) {
      const grid = document.createElement('div');
      grid.className = 'suggest-chips';
      grid.style.marginTop = '0.8rem';
      actions.forEach((act) => {
        const chip = document.createElement('button');
        chip.type = 'button';
        chip.className = 'suggest-chip';
        chip.textContent = act;
        chip.addEventListener('click', () => { chatInput.value = act; chatInput.focus(); });
        grid.appendChild(chip);
      });
      card.appendChild(grid);
    }
    sugDiv.appendChild(card);
  }

  // Human hand-off: the request lands on the clinic dashboard.
  wrapper.querySelector('#askDietitianBtn')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    const lastQuestion = [...state.chatMessages].reverse().find((m) => m.role === 'user')?.content || '';
    const resp = await postJSON('/api/care/request', { reason: 'question', message: lastQuestion.slice(0, 1000) });
    btn.disabled = false;
    if (!resp) return;
    state.chatMessages.push({ role: 'assistant', content: resp.message });
    renderHistory();
  });

  if (state._prefilledChat) {
    chatInput.value = state._prefilledChat;
    state._prefilledChat = null;
    chatInput.focus();
  }

  function nonEmpty(obj) {
    return obj && Object.keys(obj).length ? obj : null;
  }
}

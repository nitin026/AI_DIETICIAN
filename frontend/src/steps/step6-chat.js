// src/steps/step6-chat.js
import { postJSON, postFile, escapeHtml, toast } from '../api.js';
import { state } from '../state.js';

const QUICK_PROMPTS = [
  "What are good protein sources for vegetarians?",
  "How to reduce sodium in my diet?",
  "Suggest a healthy Indian breakfast",
  "How can I replace paneer in my meal plan?",
  "Make tomorrow's lunch lower in calories",
  "Explain my daily micronutrient targets"
];

export function renderChat(root) {
  const wrapper = document.createElement('div');
  wrapper.innerHTML = `
    <h2 class="step-header">💬 AI Nutrition Coach</h2>
    <p class="step-description">Ask any questions about ingredients, recipe adjustments, daily routines, or ICMR guidelines.</p>

    <!-- Quick Prompts Chips -->
    <div class="section-card" style="padding:1rem;">
      <p style="font-size:0.8rem; text-transform:uppercase; color:var(--text-muted); font-weight:600; margin-bottom:0.4rem;">💡 Quick Questions</p>
      <div id="quickPromptChips" style="display:flex; flex-wrap:wrap; gap:0.4rem;">
        ${QUICK_PROMPTS.map(p => `<span class="chip prompt-chip">${escapeHtml(p)}</span>`).join('')}
      </div>
    </div>

    <!-- Chat container -->
    <div class="section-card chat-container" style="padding:0;">
      <div class="chat-messages" id="chatMessages"></div>
      
      <!-- TTS & Options Panel -->
      <div style="display:flex; justify-content:space-between; align-items:center; padding:0.5rem 1rem; border-top:1px solid var(--border-subtle); background:rgba(255,255,255,0.01);">
        <div style="display:flex; align-items:center; gap:0.8rem; font-size:0.85rem;">
          <label style="display:inline-flex; align-items:center; gap:0.3rem; cursor:pointer;">
            <input type="checkbox" id="ttsToggle" ${state.ttsEnabled ? 'checked' : ''} /> 🔊 Auto-Speak
          </label>
          <button class="btn btn-secondary btn-sm" id="speakLastBtn" style="padding: 0.2rem 0.5rem;">🗣️ Read Last</button>
          <button class="btn btn-secondary btn-sm" id="stopSpeakBtn" style="padding: 0.2rem 0.5rem;">🛑 Stop</button>
        </div>
        
        <div style="display:flex; align-items:center; gap:0.5rem;">
          <select id="chatLanguage" style="width:auto; padding:0.3rem 1.8rem 0.3rem 0.5rem; font-size:0.8rem;">
            <option value="">🌐 Auto-detect Language</option>
            <option value="en">English</option>
            <option value="hi">Hindi (हिंदी)</option>
            <option value="hinglish">Hinglish</option>
          </select>
        </div>
      </div>

      <!-- File Attachment Preview -->
      <div id="attachmentPreview" style="padding:0.5rem 1rem; display:none; border-top:1px solid var(--border-subtle); background:rgba(244,114,182,0.04); font-size:0.85rem; color:var(--accent); align-items:center; gap:0.5rem;">
        <span>📎 Attached: <strong id="attachedFileName"></strong></span>
        <button class="btn btn-secondary btn-sm" id="removeAttachmentBtn" style="padding:0 0.4rem; font-size:0.75rem;">Remove</button>
      </div>

      <!-- Input Bar -->
      <div class="chat-input-bar">
        <!-- Image/File Attachment Button -->
        <label for="chatAttachFile" class="btn btn-secondary" style="padding:0.6rem; border-radius:50%; width:38px; height:38px; justify-content:center;">
          📎
          <input type="file" id="chatAttachFile" accept="image/*,.pdf" style="display:none;" />
        </label>
        
        <!-- Voice Input button -->
        <button class="btn btn-secondary" id="voiceRecordBtn" style="padding:0.6rem; border-radius:50%; width:38px; height:38px; justify-content:center;">
          🎙️
        </button>

        <input type="text" id="chatInput" placeholder="Ask your coach anything..." />
        <button class="btn btn-primary" id="chatSendBtn">Send →</button>
      </div>
    </div>

    <!-- Warnings / Actions Container -->
    <div id="chatSuggestions" style="margin-top:1rem;"></div>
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
  const languageSelect = document.getElementById('chatLanguage');
  const ttsToggle = document.getElementById('ttsToggle');
  const speakLastBtn = document.getElementById('speakLastBtn');
  const stopSpeakBtn = document.getElementById('stopSpeakBtn');

  let mediaRecorder = null;
  let audioChunks = [];
  let isRecording = false;
  let attachedFile = null;

  // Initialize TTS configuration
  ttsToggle.addEventListener('change', (e) => {
    state.ttsEnabled = e.target.checked;
  });

  speakLastBtn.addEventListener('click', speakLastMessage);
  stopSpeakBtn.addEventListener('click', () => {
    window.speechSynthesis.cancel();
  });

  // Load chat history
  renderHistory();

  // Quick prompt chips
  document.querySelectorAll('.prompt-chip').forEach(chip => {
    chip.addEventListener('click', () => {
      chatInput.value = chip.textContent;
      chatInput.focus();
    });
  });

  // Handle file selection
  fileInput.addEventListener('change', () => {
    if (fileInput.files.length > 0) {
      attachedFile = fileInput.files[0];
      previewName.textContent = attachedFile.name;
      previewDiv.style.display = 'flex';
    }
  });

  removeAttachBtn.addEventListener('click', () => {
    attachedFile = null;
    fileInput.value = '';
    previewDiv.style.display = 'none';
  });

  // Send message
  sendBtn.addEventListener('click', sendMessage);
  chatInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') sendMessage();
  });

  /* ── Voice input ──────────────────────────────────────────────────────────
   * Both the Web Speech API and getUserMedia require a **secure context**:
   * https://, or http:// on localhost / 127.0.0.1. Served over plain HTTP from
   * a LAN address (http://192.168.1.5:8501) `navigator.mediaDevices` is simply
   * `undefined`, and the previous code died with
   * "Cannot read properties of undefined (reading 'getUserMedia')".
   * We detect all of that up front and degrade gracefully instead.
   */

  let recognition = null;
  const SpeechRecognitionCtor = window.SpeechRecognition || window.webkitSpeechRecognition;

  function detectVoiceSupport() {
    const origin = window.location.origin || 'this address';

    if (!window.isSecureContext) {
      return {
        mode: 'none',
        short: 'Microphone needs HTTPS',
        reason:
          `Voice input is blocked on insecure connections. You're on ${origin} — ` +
          `open the app via http://localhost:8501 or serve it over https:// to use the mic. ` +
          `You can still type your question.`,
      };
    }

    if (SpeechRecognitionCtor) return { mode: 'speech', short: '', reason: '' };

    const hasGetUserMedia = !!(
      navigator.mediaDevices && typeof navigator.mediaDevices.getUserMedia === 'function'
    );

    if (hasGetUserMedia && typeof window.MediaRecorder === 'function') {
      return { mode: 'recorder', short: '', reason: '' };
    }
    if (hasGetUserMedia) {
      return {
        mode: 'none',
        short: 'Recording unsupported',
        reason: 'This browser can access the microphone but has no MediaRecorder support. Try Chrome, Edge or Firefox.',
      };
    }
    return {
      mode: 'none',
      short: 'Microphone unavailable',
      reason: 'This browser does not expose any microphone API. Try a recent Chrome, Edge, Firefox or Safari.',
    };
  }

  const voiceSupport = detectVoiceSupport();

  function markVoiceUnavailable(support) {
    // Deliberately NOT using the `disabled` attribute: a disabled button fires
    // no click event, so the user would get a dead control with no explanation.
    voiceBtn.setAttribute('aria-disabled', 'true');
    voiceBtn.classList.add('is-unavailable');
    voiceBtn.title = support.reason;
    voiceBtn.textContent = '🔇';
    voiceBtn.style.opacity = '0.45';
    voiceBtn.style.cursor = 'not-allowed';

    // Persistent inline hint so the reason is visible without hovering.
    const hint = document.createElement('div');
    hint.id = 'voiceUnavailableHint';
    hint.style.cssText =
      'padding:0.4rem 1rem 0.6rem; font-size:0.78rem; color:var(--text-muted);' +
      'display:flex; align-items:center; gap:0.4rem;';
    hint.innerHTML =
      `<span aria-hidden="true">🔇</span><span>${escapeHtml(support.short)} — ${escapeHtml(support.reason)}</span>`;
    const inputBar = voiceBtn.closest('.chat-input-bar');
    if (inputBar && inputBar.parentNode) inputBar.parentNode.insertBefore(hint, inputBar);

    voiceBtn.addEventListener('click', (e) => {
      e.preventDefault();
      toast.warning(support.reason, { title: support.short, dedupeKey: 'voice-unavailable' });
    });
  }

  function resetVoiceButton() {
    isRecording = false;
    voiceBtn.textContent = '🎙️';
    voiceBtn.classList.remove('btn-danger');
    chatInput.placeholder = 'Ask your coach anything...';
  }

  function explainMicError(err) {
    const name = err && err.name ? err.name : '';
    if (name === 'NotAllowedError' || name === 'SecurityError') {
      return 'Microphone permission was denied. Enable it for this site in your browser’s address-bar settings, then try again.';
    }
    if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
      return 'No microphone was found on this device.';
    }
    if (name === 'NotReadableError' || name === 'TrackStartError') {
      return 'Your microphone is already in use by another application.';
    }
    return `Could not start recording${name ? ` (${name})` : ''}. You can type your question instead.`;
  }

  /* ── Mode A: on-device Web Speech API ─────────────────────────── */
  function startSpeechRecognition() {
    recognition = new SpeechRecognitionCtor();
    recognition.continuous = true;
    recognition.interimResults = true;

    let lang = languageSelect.value || 'en-IN';
    if (lang === 'hi' || lang === 'hinglish') lang = 'hi-IN';
    recognition.lang = lang;

    const initialValue = chatInput.value;
    let finalTranscript = '';

    recognition.onstart = () => {
      isRecording = true;
      voiceBtn.textContent = '⏹️';
      voiceBtn.classList.add('btn-danger');
      chatInput.placeholder = 'Listening…';
    };

    recognition.onresult = (event) => {
      let interimTranscript = '';
      for (let i = event.resultIndex; i < event.results.length; ++i) {
        if (event.results[i].isFinal) finalTranscript += event.results[i][0].transcript;
        else interimTranscript += event.results[i][0].transcript;
      }
      chatInput.value = initialValue + (initialValue ? ' ' : '') + finalTranscript + interimTranscript;
    };

    recognition.onerror = (event) => {
      console.error('Speech recognition error:', event.error);
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        toast.warning(
          'Microphone permission was denied. Allow it for this site in your browser settings to use voice input.',
          { title: 'Mic blocked', dedupeKey: 'mic-denied' }
        );
      } else if (event.error === 'no-speech') {
        toast.info('Didn’t catch anything — try speaking again.', { dedupeKey: 'no-speech' });
      } else if (event.error !== 'aborted') {
        toast.warning(`Voice input stopped: ${event.error}`, { dedupeKey: 'mic-error' });
      }
      recognition = null;
      resetVoiceButton();
    };

    recognition.onend = () => {
      resetVoiceButton();
      if (finalTranscript) {
        chatInput.value = initialValue + (initialValue ? ' ' : '') + finalTranscript;
      }
      recognition = null;
    };

    recognition.start();
  }

  /* ── Mode B: MediaRecorder + backend transcription ────────────── */
  async function startMediaRecording() {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      console.error('getUserMedia failed:', err);
      toast.warning(explainMicError(err), { title: 'Microphone', dedupeKey: 'mic-denied' });
      resetVoiceButton();
      return;
    }

    // Let the browser pick a container it can actually produce.
    const preferred = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
    const mimeType = preferred.find(
      (t) => window.MediaRecorder.isTypeSupported && window.MediaRecorder.isTypeSupported(t)
    );

    mediaRecorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    audioChunks = [];

    mediaRecorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) audioChunks.push(event.data);
    };

    mediaRecorder.onstop = async () => {
      // Always release the mic — otherwise the browser keeps the "recording"
      // indicator lit and holds the device open.
      stream.getTracks().forEach((track) => track.stop());
      resetVoiceButton();

      const type = mediaRecorder.mimeType || 'audio/webm';
      const extension = type.includes('ogg') ? 'ogg' : type.includes('mp4') ? 'm4a' : 'webm';
      const audioBlob = new Blob(audioChunks, { type });
      if (audioBlob.size === 0) {
        toast.info('No audio was captured — try holding the button a little longer.');
        return;
      }

      chatInput.placeholder = 'Transcribing voice…';
      const file = new File([audioBlob], `voice.${extension}`, { type });
      const resp = await postFile('/api/voice/transcribe', file);
      if (resp && resp.transcript) {
        const initialValue = chatInput.value;
        chatInput.value = initialValue + (initialValue ? ' ' : '') + resp.transcript;
      } else if (resp) {
        toast.info('The audio came back empty — try recording again.');
      }
      chatInput.placeholder = 'Ask your coach anything...';
      mediaRecorder = null;
    };

    mediaRecorder.start();
    isRecording = true;
    voiceBtn.textContent = '⏹️';
    voiceBtn.classList.add('btn-danger');
    chatInput.placeholder = 'Recording… click again to stop';
  }

  function stopRecording() {
    if (recognition) {
      recognition.stop();
    } else if (mediaRecorder && mediaRecorder.state !== 'inactive') {
      mediaRecorder.stop();   // onstop resets the button and frees the stream
      return;
    }
    resetVoiceButton();
  }

  if (voiceSupport.mode === 'none') {
    markVoiceUnavailable(voiceSupport);
  } else {
    voiceBtn.title = voiceSupport.mode === 'speech'
      ? 'Click to dictate your question'
      : 'Click to record; audio is transcribed on the server';

    voiceBtn.addEventListener('click', async () => {
      if (isRecording) { stopRecording(); return; }
      try {
        if (voiceSupport.mode === 'speech') startSpeechRecognition();
        else await startMediaRecording();
      } catch (err) {
        console.error('Voice input failed to start:', err);
        toast.warning(explainMicError(err), { title: 'Microphone', dedupeKey: 'mic-error' });
        resetVoiceButton();
      }
    });
  }

  function renderHistory() {
    messagesDiv.innerHTML = '';
    
    if (state.chatMessages.length === 0) {
      // Add initial greeting from Assistant
      state.chatMessages.push({
        role: 'assistant',
        content: "Hello! I am your AI Nutrition Coach. How can I help you adjust your meal plan, replace ingredients, or explain your nutrient targets today?"
      });
    }

    state.chatMessages.forEach(msg => {
      const bubble = document.createElement('div');
      bubble.className = `chat-bubble ${msg.role === 'user' ? 'user' : 'assistant'}`;
      bubble.innerHTML = escapeHtml(msg.content).replace(/\n/g, '<br>');
      messagesDiv.appendChild(bubble);
    });

    messagesDiv.scrollTop = messagesDiv.scrollHeight;
  }

  async function sendMessage() {
    const text = chatInput.value.trim();
    if (!text && !attachedFile) return;

    // Add user message locally
    let userMsg = text;
    if (attachedFile) {
      userMsg = text ? `[Attached: ${attachedFile.name}] ${text}` : `[Attached: ${attachedFile.name}]`;
    }

    state.chatMessages.push({ role: 'user', content: userMsg });
    renderHistory();
    chatInput.value = '';

    // Show typing indicator
    const typingBubble = document.createElement('div');
    typingBubble.className = 'chat-bubble assistant';
    typingBubble.innerHTML = '<span class="spinner" style="width:12px; height:12px;"></span> Coach is writing...';
    messagesDiv.appendChild(typingBubble);
    messagesDiv.scrollTop = messagesDiv.scrollHeight;

    let finalQueryText = text;

    // Process image/document upload first
    if (attachedFile) {
      try {
        const attachResp = await postFile('/api/chat-image', attachedFile);
        if (attachResp && attachResp.summary) {
          finalQueryText = `[File summary: ${attachResp.summary}] ${text}`;
        }
      } catch (err) {
        console.error('Attachment analysis failed:', err);
      } finally {
        // Clear attachment preview
        attachedFile = null;
        fileInput.value = '';
        previewDiv.style.display = 'none';
      }
    }

    try {
      const payload = {
        user_id: state.userId,
        message: finalQueryText || 'Describe the attached file.',
        preferred_language: languageSelect.value || null,
        health_profile: state.healthProfile && Object.keys(state.healthProfile).length > 0 ? state.healthProfile : null,
        preference_profile: state.preferenceProfile && Object.keys(state.preferenceProfile).length > 0 ? state.preferenceProfile : null,
        daily_targets: state.nutrientResponse?.daily_targets || null,
        meal_plan: state.mealPlanResponse || null,
        grocery_list: state.groceryResponse || null
      };

      // Call chatbot API
      const resp = await postJSON('/chat', payload);
      typingBubble.remove();

      if (resp && resp.answer) {
        state.chatMessages.push({ role: 'assistant', content: resp.answer });
        renderHistory();

        // Render warnings & suggested actions
        renderSuggestions(resp);

        // Speech synthesis if enabled
        if (state.ttsEnabled) {
          speakText(resp.answer, resp.detected_language || 'English');
        }
      } else {
        throw new Error('Invalid response');
      }
    } catch (e) {
      typingBubble.remove();
      state.chatMessages.push({ role: 'assistant', content: `Sorry, I encountered an error: ${e.message}` });
      renderHistory();
    }
  }

  function renderSuggestions(resp) {
    const sugDiv = document.getElementById('chatSuggestions');
    sugDiv.innerHTML = '';

    const warnings = resp.warnings || [];
    const actions = resp.suggested_actions || [];

    if (warnings.length > 0 || actions.length > 0) {
      const card = document.createElement('div');
      card.className = 'section-card';
      card.innerHTML = '<h3>⚠️ Guidelines & Suggested Actions</h3>';

      warnings.forEach(w => {
        card.innerHTML += `<div class="alert alert-warning">${escapeHtml(w)}</div>`;
      });

      if (actions.length > 0) {
        const actionGrid = document.createElement('div');
        actionGrid.style.display = 'flex';
        actionGrid.style.flexWrap = 'wrap';
        actionGrid.style.gap = '0.5rem';
        actionGrid.style.marginTop = '0.8rem';
        
        actions.forEach(act => {
          const chip = document.createElement('span');
          chip.className = 'chip';
          chip.textContent = act;
          chip.addEventListener('click', () => {
            chatInput.value = act;
            chatInput.focus();
          });
          actionGrid.appendChild(chip);
        });
        card.appendChild(actionGrid);
      }
      sugDiv.appendChild(card);
    }
  }

  function speakText(text, language) {
    window.speechSynthesis.cancel();
    
    // Clean markdown characters so TTS doesn't read them aloud (e.g. asterisks, hashes)
    const cleanText = text
      .replace(/\*\*+/g, '')        // bold asterisks
      .replace(/\*+/g, '')         // bullet asterisks or italics
      .replace(/#+/g, '')          // headers
      .replace(/`+/g, '')          // code ticks
      .replace(/__+/g, '')         // underscores
      .replace(/_+/g, '')
      .replace(/-\s+/g, '')        // hyphen bullets
      .replace(/\[([^\]]+)\]\([^\)]+\)/g, '$1') // replace markdown links with just their text
      .trim();

    const utterance = new SpeechSynthesisUtterance(cleanText);
    
    // Choose appropriate voice
    const voices = window.speechSynthesis.getVoices();
    let selectedVoice = null;

    if (language.toLowerCase().includes('hindi') || language.toLowerCase().includes('hinglish')) {
      selectedVoice = voices.find(v => v.lang.startsWith('hi-'));
    } else {
      selectedVoice = voices.find(v => v.lang.startsWith('en-IN') || v.lang.startsWith('en-'));
    }

    if (selectedVoice) utterance.voice = selectedVoice;
    window.speechSynthesis.speak(utterance);
  }

  function speakLastMessage() {
    const assistantMsgs = state.chatMessages.filter(m => m.role === 'assistant');
    if (assistantMsgs.length > 0) {
      const lastMsg = assistantMsgs[assistantMsgs.length - 1];
      speakText(lastMsg.content, 'English');
    }
  }
}

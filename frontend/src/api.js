/**
 * API helper utilities for AI Dietitian frontend.
 * Backend: http://localhost:8000
 *
 * Every request carries the browser's anonymous session id as an `X-User-Id`
 * header (see session.js). Failures surface as non-blocking toasts instead of
 * native alert() popups.
 */

import { toast } from './toast.js';
import { getUserId, getAuthToken, clearAuthSession } from './session.js';

function getBaseUrl() {
  if (typeof window === 'undefined' || !window.location) {
    return 'http://localhost:8000';
  }
  const { hostname, port, origin } = window.location;
  // If running locally on a separate port (e.g., Live Server, Vite, etc.)
  if ((hostname === 'localhost' || hostname === '127.0.0.1') && port && port !== '8000') {
    return 'http://localhost:8000';
  }
  return origin && origin.startsWith('http') ? origin : 'http://localhost:8000';
}

const BASE_URL = getBaseUrl();

/**
 * Whether the API lives on a different origin than this page.
 *
 * It does in the two-server development setup, where the frontend is served by
 * `python -m http.server 8501` and the API answers on :8000. The session cookie
 * is what carries a login across reloads now that the token is no longer kept
 * in localStorage, and `credentials: 'same-origin'` would not send it there —
 * so a reload would silently log the developer out. `include` sends it, which
 * requires the API to allow this exact origin with credentials (see
 * CORS_ALLOW_ORIGINS).
 *
 * Serving the frontend from the backend (http://localhost:8000) avoids the
 * question entirely, and is what the README now recommends.
 */
const CROSS_ORIGIN_API =
  typeof window !== 'undefined' && window.location
    ? BASE_URL !== window.location.origin
    : false;

const DEFAULT_TIMEOUT = 180000;
const LONG_TIMEOUT = 600000;

/** Endpoints that legitimately take minutes. */
function timeoutFor(endpoint) {
  return endpoint.includes('/generate-meal-plan') ? LONG_TIMEOUT : DEFAULT_TIMEOUT;
}

/**
 * Headers attached to every request.
 *
 * `X-User-Id` used to be sent here and used to be *believed* by the server —
 * that was the authentication hole in audit item 1. It stopped being a
 * credential then; it is no longer sent at all, because a header the server
 * ignores only invites someone to start trusting it again.
 *
 * The bearer token is sent when this page still has one in memory. After a
 * reload it does not, and the request authenticates with the HttpOnly session
 * cookie instead — which is the whole point of keeping the token out of
 * localStorage.
 */
function sessionHeaders(extra = {}) {
  const headers = { ...extra };
  const token = getAuthToken();
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
}

/** Friendly label for an endpoint, used in toast copy. */
function labelFor(endpoint) {
  const map = {
    '/predict-nutrients': 'nutrient analysis',
    '/generate-meal-plan': 'meal plan',
    '/generate-grocery-list': 'grocery list',
    '/validate-ingredients': 'ingredient check',
    '/chat': 'AI coach',
    '/adherence': 'adherence log',
    '/analytics': 'health insights',
    '/reminders': 'reminders',
    '/feedback': 'feedback',
    '/api/voice': 'voice',
    '/api/clinic': 'clinic dashboard',
    '/api/observability': 'observability',
  };
  const hit = Object.keys(map).find((k) => endpoint.startsWith(k));
  return hit ? map[hit] : endpoint;
}

/** Trim long server error bodies (HTML stack traces etc.) down to something readable. */
function tidyDetail(text) {
  if (!text) return '';
  let detail = String(text).trim();
  try {
    const parsed = JSON.parse(detail);
    detail = parsed.detail || parsed.error || parsed.message || detail;
    if (typeof detail !== 'string') detail = JSON.stringify(detail);
  } catch { /* not JSON — use raw text */ }
  detail = detail.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
  return detail.length > 240 ? `${detail.slice(0, 240)}…` : detail;
}

/**
 * Central failure reporter. Logs to console and shows one toast.
 * Repeat failures of the same endpoint collapse into a single counted toast.
 */
function reportFailure(endpoint, err, { timeout, silent, retry, verb = 'Request' } = {}) {
  const label = labelFor(endpoint);
  const isAbort = err.name === 'AbortError';
  const isOffline = typeof navigator !== 'undefined' && navigator.onLine === false;
  const isNetwork = err instanceof TypeError; // fetch() rejects with TypeError on connection failure

  let message;
  let variant = 'error';
  let detail = err.status ? `${err.status} — ${tidyDetail(err.detail)}` : tidyDetail(err.message);

  if (isAbort) {
    variant = 'warning';
    message = `The ${label} request timed out after ${Math.round(timeout / 1000)}s. The server may still be working — try again in a moment.`;
    detail = endpoint;
  } else if (isOffline) {
    message = `You appear to be offline. ${verb} for ${label} could not be sent.`;
    detail = endpoint;
  } else if (isNetwork) {
    // Users are not operators: no hostnames or start-up commands here.
    message = 'We could not reach the server. Please check your connection and try again.';
    console.error(`[api] backend unreachable at ${BASE_URL}`);
    detail = endpoint;
  } else if (err.status === 409 && safetyMessage(err.detail)) {
    // The safety gate declined to produce a plan (e.g. weight loss under 18,
    // diabetes in pregnancy). Show its explanation, not a generic failure.
    variant = 'warning';
    message = safetyMessage(err.detail);
    detail = 'Please speak to a doctor or dietitian. Emergency: 112 · Ambulance: 108 · Tele-MANAS: 14416';
    // Offer the clinic team directly rather than leaving the user stranded.
    retry = () => request('/api/care/request', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason: 'safety_referral', message: message.slice(0, 1000) }),
    }, {}).then((r) => r && toast.success('Sent to the clinic team. A dietitian will contact you.'));
  } else if (err.status === 422) {
    variant = 'warning';
    message = `The ${label} request was rejected as invalid. Check the form values and try again.`;
  } else if (err.status >= 500) {
    message = `The server hit an error while building your ${label}.`;
  } else {
    message = `${verb} for ${label} failed.`;
  }

  console.error(`[api] ${verb} ${endpoint} failed:`, err);

  if (silent) return;

  (variant === 'warning' ? toast.warning : toast.error)(message, {
    detail,
    dedupeKey: `api:${endpoint}:${isAbort ? 'timeout' : err.status || 'network'}`,
    action: typeof retry === 'function'
      ? { label: err.status === 409 ? 'Ask a dietitian' : 'Retry', onClick: retry } : undefined,
  });
}

function safetyMessage(body) {
  try {
    const parsed = typeof body === 'string' ? JSON.parse(body) : body;
    const d = parsed && parsed.detail;
    return d && d.code === 'safety_referral' ? String(d.message || '') : '';
  } catch {
    return '';
  }
}

/** Turn a non-2xx response into a rich Error. */
async function toHttpError(res) {
  const body = await res.text().catch(() => '');
  const err = new Error(`Server ${res.status}: ${body || res.statusText}`);
  err.status = res.status;
  err.detail = body || res.statusText;
  return err;
}

/**
 * Shared fetch wrapper: timeout, session header, error toast.
 * Returns parsed JSON, or null on failure (same contract as before).
 */
async function request(endpoint, init, opts = {}) {
  const url = `${BASE_URL}${endpoint}`;
  const timeout = opts.timeout ?? timeoutFor(endpoint);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);

  try {
    const res = await fetch(url, {
      ...init,
      headers: sessionHeaders(init.headers),
      // The HttpOnly session cookie is the only thing carrying the session
      // after a reload, so it has to be sent even when the API is on another
      // origin — otherwise the two-server dev setup logs you out on refresh.
      credentials: CROSS_ORIGIN_API ? 'include' : 'same-origin',
      signal: opts.signal ?? controller.signal,
    });
    if (!res.ok) throw await toHttpError(res);
    if (res.status === 204) return {};
    return await res.json();
  } catch (err) {
    reportFailure(endpoint, err, { timeout, ...opts });
    if (opts.throwOnError) throw err;
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/* ── Public helpers (same signatures as before) ───────────────── */

/**
 * POST JSON to an endpoint. Returns parsed JSON or null on failure.
 * @param {object} [opts] { silent, retry, timeout, throwOnError }
 */
export async function postJSON(endpoint, body, opts = {}) {
  const payload = (body && typeof body === 'object' && !Array.isArray(body))
    ? { user_id: getUserId(), ...body }   // caller can still override
    : body;
  return request(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }, opts);
}

/** PUT JSON to an endpoint. Returns parsed JSON or null on failure. */
export async function putJSON(endpoint, body, opts = {}) {
  return request(endpoint, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }, opts);
}

/** DELETE with an optional JSON body. Returns parsed JSON ({} on 204) or null. */
export async function deleteJSON(endpoint, body, opts = {}) {
  return request(endpoint, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  }, opts);
}

/** POST a file via multipart/form-data. Returns parsed JSON or null. */
export async function postFile(endpoint, file, field = 'file', opts = {}) {
  const formData = new FormData();
  formData.append(field, file);
  formData.append('user_id', getUserId());
  return request(endpoint, { method: 'POST', body: formData }, { verb: 'Upload', ...opts });
}

/** POST a file with additional form-data fields. Returns parsed JSON or null. */
export async function postFileWithData(endpoint, file, field, data, opts = {}) {
  const formData = new FormData();
  formData.append(field, file);
  formData.append('user_id', getUserId());
  if (data && typeof data === 'object') {
    for (const [key, value] of Object.entries(data)) {
      if (value !== undefined && value !== null) formData.append(key, value);
    }
  }
  return request(endpoint, { method: 'POST', body: formData }, { verb: 'Upload', ...opts });
}

/** GET JSON from an endpoint. Returns parsed JSON or null. */
/**
 * POST to a server-sent-events endpoint and hand each event to `onEvent`.
 *
 * Used by the coach chat. /chat waits for the whole answer, which on a slow
 * mobile connection meant a long blank wait; /chat/stream sends the reply as
 * the model writes it. Events: meta, delta {text}, replace {text}, error,
 * done {message_id, sources}. Resolves true when a `done` event arrived.
 */
export async function postStream(endpoint, body, onEvent, opts = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), opts.timeout ?? DEFAULT_TIMEOUT);
  try {
    const res = await fetch(`${BASE_URL}${endpoint}`, {
      method: 'POST',
      headers: sessionHeaders({ 'Content-Type': 'application/json', Accept: 'text/event-stream' }),
      body: JSON.stringify(body),
      credentials: CROSS_ORIGIN_API ? 'include' : 'same-origin',
      signal: controller.signal,
    });
    if (!res.ok || !res.body) throw await toHttpError(res);
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let finished = false;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf('\n\n')) !== -1) {
        const frame = buffer.slice(0, cut);
        buffer = buffer.slice(cut + 2);
        let event = 'message';
        const data = [];
        frame.split('\n').forEach((line) => {
          if (line.startsWith('event:')) event = line.slice(6).trim();
          else if (line.startsWith('data:')) data.push(line.slice(5).trimStart());
        });
        if (!data.length) continue;
        let payload;
        try { payload = JSON.parse(data.join('\n')); } catch { continue; }
        if (event === 'done') finished = true;
        onEvent(event, payload);
      }
    }
    return finished;
  } catch (err) {
    reportFailure(endpoint, err, { timeout: opts.timeout ?? DEFAULT_TIMEOUT, silent: opts.silent });
    return false;
  } finally {
    clearTimeout(timer);
  }
}

export async function getJSON(endpoint, opts = {}) {
  return request(endpoint, { method: 'GET' }, opts);
}

/**
 * Kick off a long backend job and poll until it finishes.
 * Pairs with the async meal-plan endpoints (see backend/services/job_service.py).
 *
 *   const plan = await runJob('/generate-meal-plan/async', payload, {
 *     onProgress: (job) => console.log(job.progress),
 *   });
 *
 * @returns {Promise<object|null>} the job result, or null if it failed.
 */
export async function runJob(startEndpoint, body, opts = {}) {
  const {
    statusEndpoint = (id) => `${startEndpoint.replace(/\/async$/, '')}/jobs/${id}`,
    intervalMs = 2000,
    maxWaitMs = LONG_TIMEOUT,
    onProgress,
  } = opts;

  const started = await postJSON(startEndpoint, body, { timeout: 30000 });
  if (!started || !started.job_id) return null;

  const deadline = Date.now() + maxWaitMs;
  let delay = intervalMs;

  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, delay));
    delay = Math.min(delay * 1.25, 8000); // gentle backoff

    const job = await getJSON(statusEndpoint(started.job_id), { silent: true, timeout: 30000 });
    if (!job) continue; // transient poll failure — keep trying until the deadline

    if (typeof onProgress === 'function') onProgress(job);

    if (job.status === 'completed') return job.result;
    if (job.status === 'cancelled') return null;
    if (job.status === 'failed') {
      toast.error(`Meal plan generation failed.`, { detail: job.error || 'Unknown server error' });
      return null;
    }
  }

  toast.warning('This is taking longer than expected. The plan is still generating — check back shortly.');
  return null;
}

/** Escape HTML entities to prevent XSS when inserting user content. */
export function escapeHtml(str) {
  if (typeof str !== 'string') return '';
  const map = {
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#039;',
  };
  return str.replace(/[&<>"']/g, (ch) => map[ch]);
}

export { toast };

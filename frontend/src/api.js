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
    message = `Could not reach the backend at ${BASE_URL}. Is it running? (uvicorn backend.main:app --port 8000)`;
    detail = endpoint;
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

  toast.error(message, {
    detail,
    dedupeKey: `api:${endpoint}:${isAbort ? 'timeout' : err.status || 'network'}`,
    action: typeof retry === 'function' ? { label: 'Retry', onClick: retry } : undefined,
  });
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
      // The session cookie is HttpOnly, so it is the only thing carrying the
      // session after a reload. This is fetch's default for same-origin, and
      // stating it means moving the frontend to another origin fails loudly
      // rather than silently logging everybody out.
      credentials: 'same-origin',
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

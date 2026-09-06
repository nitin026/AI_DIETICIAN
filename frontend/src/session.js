/**
 * src/session.js
 * Anonymous, per-browser session identity.
 *
 * Replaces the hardcoded 'demo-user'. On first load we mint a UUID, persist it
 * in localStorage, and send it with every API call (body `user_id` + the
 * `X-User-Id` header). Two people on the same backend no longer overwrite each
 * other's profile, meal plan, adherence log or chat history.
 *
 * This is *identity*, not *authentication*: a user can read their own data if
 * they keep the id, and could forge someone else's if they learned it. That is
 * the right trade-off for a demo/prototype. See the note at the bottom of this
 * file for the upgrade path to signed sessions.
 */

const STORAGE_KEY = 'aiDietitian.userId';
const LEGACY_ID = 'demo-user';

/** RFC-4122 v4 UUID, with a fallback for insecure/older contexts. */
function generateUuid() {
  // crypto.randomUUID needs a secure context (https or localhost).
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    try { return crypto.randomUUID(); } catch { /* fall through */ }
  }
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
    bytes[8] = (bytes[8] & 0x3f) | 0x80; // variant 10
    const hex = [...bytes].map((b) => b.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }
  // Last resort — not cryptographically strong, but still collision-safe enough
  // for an anonymous prototype session.
  return 'u-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12);
}

/** In-memory fallback when localStorage is unavailable (private mode, iframes). */
let memoryId = null;

function readStored() {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStored(value) {
  try {
    window.localStorage.setItem(STORAGE_KEY, value);
    return true;
  } catch {
    return false;
  }
}

/**
 * Return this browser's stable user id, creating and persisting one on first
 * call. Safe to call as often as you like.
 */
export function getUserId() {
  if (memoryId) return memoryId;

  let id = readStored();

  // Migrate anyone still carrying the old shared demo id.
  if (!id || id === LEGACY_ID) {
    id = generateUuid();
    if (!writeStored(id)) {
      console.warn('[session] localStorage unavailable — user id will reset on reload.');
    }
  }

  memoryId = id;
  return id;
}

/** Wipe local identity and mint a new one. Returns the new id. */
export function resetUserId() {
  memoryId = null;
  try { window.localStorage.removeItem(STORAGE_KEY); } catch { /* ignore */ }
  return getUserId();
}

/** Short, human-friendly form for display in the UI (e.g. "a3f1-9c02"). */
export function shortUserId(id = getUserId()) {
  const compact = String(id).replace(/-/g, '');
  return `${compact.slice(0, 4)}-${compact.slice(4, 8)}`;
}

/**
 * Adopt an id supplied out-of-band — e.g. `?uid=<uuid>` in the URL, so a user
 * can carry a session to another device or a clinician can open a shared plan.
 * Called once from main.js on boot.
 */
export function adoptUserIdFromUrl() {
  try {
    const incoming = new URLSearchParams(window.location.search).get('uid');
    if (incoming && /^[A-Za-z0-9-]{8,64}$/.test(incoming) && incoming !== LEGACY_ID) {
      writeStored(incoming);
      memoryId = incoming;
      return incoming;
    }
  } catch { /* ignore */ }
  return null;
}

/*
 * ── Upgrade path to real auth ──────────────────────────────────────────────
 * When you need actual accounts, keep this module's public surface and change
 * what backs it:
 *   1. Backend issues an opaque, signed session token (JWT or itsdangerous)
 *      from POST /session, set as an HttpOnly + Secure + SameSite=Lax cookie.
 *   2. api.js switches to `credentials: 'include'` and stops sending user_id.
 *   3. Backend derives user_id from the verified cookie in the
 *      `current_user_id` dependency (backend/deps.py) instead of trusting the
 *      request body. The dependency signature does not change, so no router
 *      needs to be touched.
 */

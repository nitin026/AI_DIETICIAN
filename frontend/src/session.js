/**
 * src/session.js
 * ==============
 *
 * User session state.
 *
 * The access token used to be written to `localStorage`, where it survived
 * restarts and where any script running on the page could read it. That is the
 * standard XSS-exfiltration target: one injected script and the attacker walks
 * away with a token good for a fortnight against an account holding diagnoses
 * and medication lists.
 *
 * The token now lives in a module variable and nowhere else. What persists a
 * login across reloads is the `HttpOnly` session cookie the server sets at
 * login and signup — the browser attaches it automatically and script cannot
 * read it, so there is nothing on this page for an injected script to steal.
 *
 * The non-secret parts of the session (display name, user id, onboarding flag)
 * are still cached in `localStorage`, because they are not credentials and
 * having them avoids a round trip before the first paint. `restoreSession()`
 * asks the server who the caller actually is; the cache is a convenience, never
 * an authority.
 */

const USER_KEY = 'aiDietitian.user';
const STORAGE_KEY = 'aiDietitian.userId';
/** Removed in favour of the HttpOnly cookie; cleared on sight. */
const LEGACY_TOKEN_KEY = 'aiDietitian.authToken';

let memoryToken = null;
let memoryUser = null;

/**
 * Any token left by a previous version is deleted, not adopted. Carrying it
 * forward would preserve exactly the exposure this change removes.
 */
function dropLegacyToken() {
  try {
    window.localStorage.removeItem(LEGACY_TOKEN_KEY);
  } catch {
    // Storage unavailable (private mode, blocked cookies) — nothing to remove.
  }
}
dropLegacyToken();

export function getAuthToken() {
  // Null after a reload, and that is correct: the cookie authenticates the
  // request, so callers must not treat a missing token as "logged out".
  return memoryToken;
}

export function getCurrentUser() {
  if (memoryUser) return memoryUser;
  try {
    const raw = window.localStorage.getItem(USER_KEY);
    if (raw) {
      memoryUser = JSON.parse(raw);
      return memoryUser;
    }
  } catch {
    // fallback
  }
  return null;
}

export function setAuthSession(token, user) {
  memoryToken = token || null;
  memoryUser = user;
  dropLegacyToken();
  try {
    if (user) {
      window.localStorage.setItem(USER_KEY, JSON.stringify(user));
      if (user.id) {
        window.localStorage.setItem(STORAGE_KEY, user.id);
      }
    } else {
      window.localStorage.removeItem(USER_KEY);
    }
  } catch (err) {
    console.warn('[session] localStorage write error:', err);
  }
}

export function updateCurrentUser(updates) {
  const current = getCurrentUser() || {};
  const merged = { ...current, ...updates };
  setAuthSession(memoryToken, merged);
  return merged;
}

export function clearAuthSession() {
  memoryToken = null;
  memoryUser = null;
  try {
    window.localStorage.removeItem(USER_KEY);
    window.localStorage.removeItem(STORAGE_KEY);
    window.localStorage.removeItem(LEGACY_TOKEN_KEY);
  } catch {
    // ignore
  }
}

/**
 * Whether this browser believes it has a session.
 *
 * Deliberately does not require an in-memory token: after a reload there is
 * none, and the cookie is what carries the session. The server is the only
 * thing that can actually answer this — `/api/auth/me` returning 401 is what
 * proves a session is gone.
 */
export function isAuthenticated() {
  return Boolean(getCurrentUser());
}

export function getUserId() {
  const user = getCurrentUser();
  if (user && user.id) return user.id;

  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored) return stored;
  } catch {
    // fallback
  }
  return 'guest-user';
}

export function shortUserId(id = getUserId()) {
  const compact = String(id).replace(/-/g, '');
  return `${compact.slice(0, 4)}-${compact.slice(4, 8)}`;
}

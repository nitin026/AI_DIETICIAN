/**
 * src/session.js
 * User session and authentication state manager.
 * Stores JWT authentication tokens, user account info, and session persistence.
 */

const TOKEN_KEY = 'aiDietitian.authToken';
const USER_KEY = 'aiDietitian.user';
const STORAGE_KEY = 'aiDietitian.userId';

let memoryToken = null;
let memoryUser = null;

export function getAuthToken() {
  if (memoryToken) return memoryToken;
  try {
    const token = window.localStorage.getItem(TOKEN_KEY);
    memoryToken = token;
    return token;
  } catch {
    return null;
  }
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
  memoryToken = token;
  memoryUser = user;
  try {
    if (token) {
      window.localStorage.setItem(TOKEN_KEY, token);
    } else {
      window.localStorage.removeItem(TOKEN_KEY);
    }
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
  setAuthSession(getAuthToken(), merged);
  return merged;
}

export function clearAuthSession() {
  memoryToken = null;
  memoryUser = null;
  try {
    window.localStorage.removeItem(TOKEN_KEY);
    window.localStorage.removeItem(USER_KEY);
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore
  }
}

export function isAuthenticated() {
  return Boolean(getAuthToken() && getCurrentUser());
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

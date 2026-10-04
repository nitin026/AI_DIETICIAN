/**
 * src/ui.js — shared presentation primitives
 *
 * Every step previously hand-rolled its own loading spinner, empty state and
 * error block, so the same three situations looked different in eleven places
 * and half of them had no empty state at all. These are the shared versions.
 *
 * Three conventions worth stating, because they are what separates this from
 * the earlier ad-hoc markup:
 *
 *   1. LOADING IS A SKELETON, NOT A SPINNER. A skeleton in the shape of the
 *      content that is coming tells the user what to expect and stops the
 *      layout jumping when data lands. A spinner tells them only that
 *      something is happening.
 *   2. EVERY EMPTY STATE OFFERS AN ACTION. "No data" is a dead end; "No meals
 *      yet — generate your plan" is a next step.
 *   3. EVERY ERROR OFFERS A RETRY. Network failures on Indian mobile data are
 *      routine, not exceptional, and the fix is almost always "try again".
 */

import { escapeHtml } from './api.js';
import { t, formatINR } from './i18n.js';

/* ── Loading skeletons ─────────────────────────────────────────────── */

/**
 * A skeleton placeholder shaped like the content being fetched.
 * @param {'card'|'list'|'metrics'|'chart'|'table'} shape
 * @param {number} count how many blocks to draw
 */
export function skeleton(shape = 'card', count = 3) {
  const block = {
    card: '<div class="sk sk-card"><div class="sk-line w60"></div><div class="sk-line w90"></div><div class="sk-line w75"></div></div>',
    list: '<div class="sk sk-row"><div class="sk-dot"></div><div class="sk-line w80"></div></div>',
    metrics: '<div class="sk sk-metric"><div class="sk-line w40"></div><div class="sk-line w70"></div></div>',
    chart: '<div class="sk sk-chart"></div>',
    table: '<div class="sk sk-row"><div class="sk-line w25"></div><div class="sk-line w25"></div><div class="sk-line w25"></div></div>',
  }[shape] || '<div class="sk sk-card"></div>';

  const wrapClass = shape === 'metrics' ? 'sk-wrap sk-grid' : 'sk-wrap';
  return `<div class="${wrapClass}" role="status" aria-live="polite" aria-busy="true">
    <span class="sr-only">${escapeHtml(t('common.loading'))}</span>
    ${block.repeat(count)}
  </div>`;
}

/** Swap a container into its loading state. */
export function showSkeleton(el, shape, count) {
  if (el) el.innerHTML = skeleton(shape, count);
}

/* ── Empty state ───────────────────────────────────────────────────── */

/**
 * @param {{icon?:string, title:string, body?:string, actionLabel?:string, actionId?:string}} opts
 */
export function emptyState({ icon = '📭', title, body = '', actionLabel, actionId }) {
  return `
    <div class="empty-state">
      <div class="empty-icon" aria-hidden="true">${icon}</div>
      <h4 class="empty-title">${escapeHtml(title)}</h4>
      ${body ? `<p class="empty-body">${escapeHtml(body)}</p>` : ''}
      ${actionLabel && actionId
        ? `<button class="btn btn-primary" id="${actionId}">${escapeHtml(actionLabel)}</button>`
        : ''}
    </div>`;
}

/* ── Error state ───────────────────────────────────────────────────── */

/**
 * Renders a recoverable error with a retry button wired to `onRetry`.
 * Network errors are phrased as connection problems rather than dumping a
 * stack-trace-flavoured message at someone standing in a market with two bars
 * of signal.
 */
export function errorState(el, err, onRetry) {
  if (!el) return;
  const raw = (err && err.message) || String(err || 'Unknown error');
  const isNetwork = /failed to fetch|networkerror|load failed|timeout|aborted/i.test(raw);

  const title = isNetwork ? t('error.offline') : t('error.generic');
  const detail = isNetwork ? t('error.offlineHint') : raw;

  el.innerHTML = `
    <div class="error-state" role="alert">
      <div class="empty-icon" aria-hidden="true">${isNetwork ? '📡' : '⚠️'}</div>
      <h4 class="empty-title">${escapeHtml(title)}</h4>
      <p class="empty-body">${escapeHtml(detail)}</p>
      <button class="btn btn-primary" data-retry>${escapeHtml(t('common.retry'))}</button>
    </div>`;

  const btn = el.querySelector('[data-retry]');
  if (btn && typeof onRetry === 'function') btn.addEventListener('click', onRetry);
}

/* ── Buttons that show their own progress ──────────────────────────── */

/**
 * Puts a button into a busy state and returns a restore function.
 * Keeping the width fixed stops the row reflowing when the label changes,
 * which is the usual cause of a button "jumping" under the user's thumb.
 */
export function busyButton(btn, busyLabel) {
  if (!btn) return () => {};
  const original = btn.innerHTML;
  const width = btn.offsetWidth;
  btn.style.minWidth = `${width}px`;
  btn.disabled = true;
  btn.setAttribute('aria-busy', 'true');
  btn.innerHTML = `<span class="spinner spinner-sm"></span> ${escapeHtml(busyLabel || t('common.loading'))}`;
  return () => {
    btn.disabled = false;
    btn.removeAttribute('aria-busy');
    btn.innerHTML = original;
    btn.style.minWidth = '';
  };
}

/* ── Money ─────────────────────────────────────────────────────────── */

/**
 * Indian currency, grouped the Indian way (₹1,23,456 not ₹123,456).
 * Delegates to i18n so there is one implementation.
 */
export function inr(value, opts) {
  return formatINR(value, opts);
}

/**
 * Renders a cost against a daily budget band, so the number means something.
 * Budget bands come from PreferenceProfile: low ₹100–200, medium ₹200–400,
 * high ₹400+ per day.
 */
export function budgetVerdict(dailyCost, band) {
  const ceilings = { low: 200, medium: 400, high: Infinity };
  const ceiling = ceilings[band] ?? 400;
  if (dailyCost <= ceiling) {
    return { cls: 'badge-success', text: t('grocery.withinBudget') };
  }
  const over = Math.round(((dailyCost - ceiling) / ceiling) * 100);
  return { cls: 'badge-warning', text: `${t('grocery.overBudget')} ${over}%` };
}

/* ── Small formatting helpers ──────────────────────────────────────── */

/** "1 h 25 min" / "25 min" — never "85 minutes", which nobody parses at a glance. */
export function minutes(mins) {
  const m = Number(mins) || 0;
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  const rem = m % 60;
  return rem ? `${h} h ${rem} min` : `${h} h`;
}

/** A date the way it is written in India: 6 Sep 2026. */
export function formatDate(value, lang) {
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return String(value ?? '');
  return d.toLocaleDateString(lang === 'hi' ? 'hi-IN' : 'en-IN',
    { day: 'numeric', month: 'short', year: 'numeric' });
}

/** Progress bar with an accessible value, used for adherence and coverage. */
export function progressBar(percent, label) {
  const pct = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
  const tone = pct >= 80 ? 'good' : pct >= 50 ? 'mid' : 'low';
  return `
    <div class="progress-bar" role="progressbar" aria-valuenow="${pct}"
         aria-valuemin="0" aria-valuemax="100"
         ${label ? `aria-label="${escapeHtml(label)}"` : ''}>
      <div class="progress-fill tone-${tone}" style="width:${pct}%"></div>
    </div>`;
}

/** Section heading with an optional right-aligned action slot. */
export function sectionHeader(icon, title, rightHtml = '') {
  return `<div class="section-head">
    <h3>${icon} ${escapeHtml(title)}</h3>
    ${rightHtml ? `<div class="section-head-actions">${rightHtml}</div>` : ''}
  </div>`;
}

/**
 * Plotly layout matching the current theme. Every chart in the app used
 * hard-coded dark colours, so all of them were invisible in light mode.
 */
export function chartTheme() {
  const dark = document.documentElement.getAttribute('data-theme') === 'dark';
  const font = dark ? '#a8b8b0' : '#475569';
  const grid = dark ? 'rgba(255,255,255,0.07)' : 'rgba(15,23,42,0.08)';
  return {
    font: { color: font, family: 'Inter, sans-serif', size: 12 },
    paper_bgcolor: 'transparent',
    plot_bgcolor: 'transparent',
    xaxis: { color: font, gridcolor: grid, zerolinecolor: grid },
    yaxis: { color: font, gridcolor: grid, zerolinecolor: grid },
    margin: { t: 40, r: 16, b: 60, l: 52 },
    colorway: ['#15803d', '#7c3aed', '#ea580c', '#0891b2', '#dc2626'],
  };
}

export const PLOTLY_CONFIG = { responsive: true, displayModeBar: false };


/**
 * Calendar dates in India Standard Time. `toISOString()` is UTC, so between
 * midnight and 5:30 AM in India it returned yesterday: the date picker's max
 * blocked the real date, today's meals were filed under yesterday, and
 * streaks broke.
 */
const IST_DATE = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit',
});

export function isoDateIST(date = new Date()) {
  return IST_DATE.format(date);
}

export function todayIST() {
  return isoDateIST(new Date());
}

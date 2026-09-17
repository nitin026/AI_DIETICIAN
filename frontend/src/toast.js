/**
 * src/toast.js
 * Lightweight, dependency-free toast notifications for AI Dietitian.
 *
 * Replaces blocking `alert()` popups. No build step, no framework.
 *
 *   import { toast } from './toast.js';
 *   toast.error('Request timed out');
 *   toast.success('Meal plan saved');
 *   const t = toast.loading('Generating meal plan…');  // sticky
 *   t.update('Almost done…');
 *   t.dismiss();
 */

const CONTAINER_ID = 'ad-toast-container';
const STYLE_ID = 'ad-toast-styles';
const MAX_VISIBLE = 4;

const VARIANTS = {
  info:    { icon: 'i',  duration: 4500 },
  success: { icon: '✓', duration: 3500 },
  warning: { icon: '!',  duration: 7000 },
  error:   { icon: '✕', duration: 9000 },
  loading: { icon: '',   duration: 0 },   // 0 = sticky, dismiss manually
};

/* ── One-time style injection ─────────────────────────────────── */

const CSS = `
#${CONTAINER_ID}{
  position:fixed; z-index:99999; bottom:1.25rem; right:1.25rem;
  display:flex; flex-direction:column; gap:.6rem; align-items:flex-end;
  max-width:min(420px, calc(100vw - 2.5rem)); pointer-events:none;
  font-family:var(--font-primary, 'Inter', system-ui, sans-serif);
}
.ad-toast{
  pointer-events:auto; display:flex; align-items:flex-start; gap:.7rem;
  width:100%; padding:.75rem .85rem;
  background:var(--bg-card, #ffffff);
  backdrop-filter:blur(var(--card-blur, 12px));
  -webkit-backdrop-filter:blur(var(--card-blur, 12px));
  border:1px solid var(--border-subtle, #e2e8e0);
  border-left:3px solid var(--ad-toast-accent, var(--primary, #15803d));
  border-radius:var(--radius-md, 12px);
  box-shadow:var(--shadow-lg, 0 12px 32px rgba(16,24,40,.14));
  color:var(--text-primary, #14251c); font-size:.9rem; line-height:1.45;
  opacity:0; transform:translateY(10px) scale(.98);
  transition:opacity .22s ease, transform .22s ease;
}
.ad-toast.ad-toast-in{ opacity:1; transform:translateY(0) scale(1); }
.ad-toast.ad-toast-out{ opacity:0; transform:translateY(6px) scale(.98); }
.ad-toast-icon{
  flex:0 0 20px; height:20px; width:20px; margin-top:.1rem;
  display:grid; place-items:center; border-radius:50%;
  background:var(--ad-toast-accent, var(--primary, #15803d));
  color:var(--text-on-accent, #fff); font-size:.72rem; font-weight:800; line-height:1;
}
.ad-toast-body{ flex:1 1 auto; min-width:0; }
.ad-toast-title{
  font-weight:600; font-size:.74rem; letter-spacing:.04em;
  text-transform:uppercase; color:var(--ad-toast-accent, var(--primary,#15803d));
  margin-bottom:.15rem;
}
.ad-toast-msg{ word-break:break-word; overflow-wrap:anywhere; }
.ad-toast-msg .ad-toast-detail{
  display:block; margin-top:.3rem; font-size:.78rem;
  color:var(--text-muted, #64748b); font-family:var(--font-mono, monospace);
  max-height:6.5em; overflow:auto;
}
.ad-toast-action{
  margin-top:.5rem; background:transparent; cursor:pointer;
  border:1px solid var(--ad-toast-accent, var(--primary,#15803d));
  color:var(--ad-toast-accent, var(--primary,#15803d));
  border-radius:var(--radius-sm, 8px); padding:.25rem .6rem;
  font-size:.78rem; font-weight:600; font-family:inherit;
}
.ad-toast-action:hover{ background:var(--bg-subtle, #f1f5f0); }
.ad-toast-close{
  flex:0 0 auto; min-width:28px; min-height:28px; background:transparent; border:0; cursor:pointer;
  color:var(--text-muted, #64748b); font-size:1rem; line-height:1;
  padding:0 .1rem; font-family:inherit;
}
.ad-toast-close:hover{ color:var(--text-primary, #14251c); }
.ad-toast-count{
  display:inline-block; margin-left:.4rem; padding:0 .35rem;
  border-radius:999px; font-size:.7rem; font-weight:700;
  background:var(--ad-toast-accent, var(--primary,#15803d)); color:var(--text-on-accent,#fff);
}
.ad-toast-spinner{
  width:14px; height:14px; border-radius:50%;
  border:2px solid var(--border-subtle, #e2e8e0);
  border-top-color:var(--ad-toast-accent, var(--primary,#15803d));
  animation:ad-toast-spin .7s linear infinite; background:transparent;
}
@keyframes ad-toast-spin{ to{ transform:rotate(360deg); } }
@media (max-width:520px){
  #${CONTAINER_ID}{ left:.75rem; right:.75rem; max-width:none; align-items:stretch;
    bottom:calc(1rem + env(safe-area-inset-bottom)); }
}
@media (prefers-reduced-motion:reduce){
  .ad-toast{ transition:none; }
  .ad-toast-spinner{ animation-duration:2s; }
}
`;

function ensureStyles() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement('style');
  style.id = STYLE_ID;
  style.textContent = CSS;
  document.head.appendChild(style);
}

function ensureContainer() {
  ensureStyles();
  let el = document.getElementById(CONTAINER_ID);
  if (!el) {
    el = document.createElement('div');
    el.id = CONTAINER_ID;
    el.setAttribute('role', 'region');
    el.setAttribute('aria-label', 'Notifications');
    el.setAttribute('aria-live', 'polite');
    document.body.appendChild(el);
  }
  return el;
}

/* ── Core ─────────────────────────────────────────────────────── */

const live = new Map(); // dedupeKey -> handle

function accentFor(variant) {
  return {
    info: 'var(--primary, #15803d)',
    success: 'var(--success, #22c55e)',
    warning: 'var(--warning, #f59e0b)',
    error: 'var(--danger, #ef4444)',
    loading: 'var(--secondary, #a78bfa)',
  }[variant] || 'var(--primary, #15803d)';
}

/**
 * Show a toast.
 * @param {string} message            Main text (inserted as textContent — safe).
 * @param {object} [opts]
 * @param {'info'|'success'|'warning'|'error'|'loading'} [opts.variant='info']
 * @param {string} [opts.title]       Small uppercase label. Defaults per variant.
 * @param {string} [opts.detail]      Secondary monospace line (e.g. server text).
 * @param {number} [opts.duration]    ms; 0 or Infinity keeps it until dismissed.
 * @param {{label:string, onClick:Function}} [opts.action]  Optional button.
 * @param {string} [opts.dedupeKey]   Repeats collapse into a counter badge.
 * @returns {{dismiss:Function, update:Function, el:HTMLElement}}
 */
export function showToast(message, opts = {}) {
  const {
    variant = 'info',
    title,
    detail,
    action,
    dedupeKey = `${variant}:${message}`,
  } = opts;

  const spec = VARIANTS[variant] || VARIANTS.info;
  const duration = opts.duration !== undefined ? opts.duration : spec.duration;

  // Collapse repeats of the same message into a count badge.
  const existing = live.get(dedupeKey);
  if (existing && existing.el.isConnected) {
    existing.bump();
    return existing.handle;
  }

  const container = ensureContainer();

  const el = document.createElement('div');
  el.className = 'ad-toast';
  el.style.setProperty('--ad-toast-accent', accentFor(variant));
  el.setAttribute('role', variant === 'error' || variant === 'warning' ? 'alert' : 'status');

  const icon = document.createElement('div');
  if (variant === 'loading') {
    icon.className = 'ad-toast-spinner';
    icon.style.flex = '0 0 14px';
    icon.style.marginTop = '.2rem';
  } else {
    icon.className = 'ad-toast-icon';
    icon.textContent = spec.icon;
  }
  icon.setAttribute('aria-hidden', 'true');

  const body = document.createElement('div');
  body.className = 'ad-toast-body';

  const titleText = title !== undefined ? title : {
    error: 'Something went wrong',
    warning: 'Heads up',
    success: 'Done',
    loading: 'Working',
    info: '',
  }[variant];

  let countBadge = null;
  if (titleText) {
    const t = document.createElement('div');
    t.className = 'ad-toast-title';
    t.textContent = titleText;
    countBadge = document.createElement('span');
    countBadge.className = 'ad-toast-count';
    countBadge.hidden = true;
    t.appendChild(countBadge);
    body.appendChild(t);
  }

  const msg = document.createElement('div');
  msg.className = 'ad-toast-msg';
  msg.textContent = message;
  if (detail) {
    const d = document.createElement('span');
    d.className = 'ad-toast-detail';
    d.textContent = detail;
    msg.appendChild(d);
  }
  body.appendChild(msg);

  if (action && typeof action.onClick === 'function') {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'ad-toast-action';
    btn.textContent = action.label || 'Retry';
    btn.addEventListener('click', () => { dismiss(); action.onClick(); });
    body.appendChild(btn);
  }

  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'ad-toast-close';
  close.setAttribute('aria-label', 'Dismiss notification');
  close.textContent = '✕';
  close.addEventListener('click', () => dismiss());

  el.append(icon, body, close);
  container.appendChild(el);

  // Trim the stack oldest-first.
  while (container.children.length > MAX_VISIBLE) container.firstElementChild.remove();

  requestAnimationFrame(() => el.classList.add('ad-toast-in'));

  let timer = null;
  let count = 1;
  let removed = false;

  function arm() {
    if (timer) clearTimeout(timer);
    if (duration && Number.isFinite(duration)) timer = setTimeout(dismiss, duration);
  }

  function dismiss() {
    if (removed) return;
    removed = true;
    if (timer) clearTimeout(timer);
    live.delete(dedupeKey);
    el.classList.add('ad-toast-out');
    el.classList.remove('ad-toast-in');
    setTimeout(() => el.remove(), 240);
  }

  function update(nextMessage, nextOpts = {}) {
    if (nextMessage !== undefined) msg.firstChild.textContent = nextMessage;
    if (nextOpts.variant) el.style.setProperty('--ad-toast-accent', accentFor(nextOpts.variant));
    arm();
  }

  function bump() {
    count += 1;
    if (countBadge) { countBadge.hidden = false; countBadge.textContent = String(count); }
    arm();
  }

  // Pause the countdown while the user is reading / hovering.
  el.addEventListener('mouseenter', () => { if (timer) clearTimeout(timer); });
  el.addEventListener('mouseleave', arm);

  arm();

  const handle = { dismiss, update, el };
  live.set(dedupeKey, { el, bump, handle });
  return handle;
}

export function dismissAllToasts() {
  for (const entry of live.values()) entry.handle.dismiss();
}

export const toast = {
  info:    (m, o) => showToast(m, { ...o, variant: 'info' }),
  success: (m, o) => showToast(m, { ...o, variant: 'success' }),
  warning: (m, o) => showToast(m, { ...o, variant: 'warning' }),
  error:   (m, o) => showToast(m, { ...o, variant: 'error' }),
  loading: (m, o) => showToast(m, { ...o, variant: 'loading', duration: 0 }),
  dismissAll: dismissAllToasts,
};

export default toast;

/**
 * AI Dietitian — Main Orchestrator
 *
 * Adds three things the previous version lacked, all aimed at Indian users on
 * mid-range Android phones:
 *   * a Hindi/English interface toggle that re-renders in place
 *   * a light/dark theme toggle, defaulting to light because most users are
 *     outdoors or under bright tube light, where a dark UI is hard to read
 *   * a real mobile navigation drawer, because the old fixed sidebar left the
 *     content area unusably narrow below ~700px
 */

import { state } from './state.js';
import { t, getUILanguage, setUILanguage, UI_LANGUAGES } from './i18n.js';
import { warmUpVoices } from './voice-input.js';
import { escapeHtml, postJSON, getJSON } from './api.js';
import {
  isAuthenticated, getCurrentUser, clearAuthSession, getUserId, setAuthSession,
} from './session.js';

import { renderAuth } from './steps/auth-view.js';
import { renderOnboarding } from './steps/onboarding-wizard.js';
import { renderDashboard } from './steps/dashboard-view.js';
import { renderProfile } from './steps/step1-profile.js';
import { renderPreferences } from './steps/step2-preferences.js';
import { renderNutrients } from './steps/step3-nutrients.js';
import { renderMealPlan } from './steps/step4-mealplan.js';
import { renderGrocery } from './steps/step5-grocery.js';
import { renderChat } from './steps/step6-chat.js';
import { renderAdherence } from './steps/step7-adherence.js';
import { renderInsights } from './steps/step8-insights.js';
import { renderCommunications } from './steps/step9-communications.js';
import { renderDoctor } from './steps/step10-doctor.js';
import { renderObservability } from './steps/step11-observability.js';
import { renderMetabolicLab } from './steps/metabolic-view.js';
import { renderPrivacy } from './steps/privacy-view.js';
import { toast } from './toast.js';

/* ── Steps ─────────────────────────────────────────────────────────── */

const STEPS = [
  { id: 0,  icon: '📊', key: 'nav.dashboard',      render: (root) => renderDashboard(root, goToStep), group: 'overview' },
  { id: 1,  icon: '📝', key: 'nav.profile',        render: renderProfile,       group: 'plan' },
  { id: 2,  icon: '🥗', key: 'nav.preferences',    render: renderPreferences,   group: 'plan' },
  { id: 3,  icon: '🔬', key: 'nav.nutrients',      render: renderNutrients,     group: 'plan' },
  { id: 4,  icon: '🍽️', key: 'nav.mealplan',       render: renderMealPlan,      group: 'plan' },
  { id: 5,  icon: '🛒', key: 'nav.grocery',        render: renderGrocery,       group: 'plan' },
  { id: 6,  icon: '💬', key: 'nav.chat',           render: renderChat,          group: 'daily' },
  { id: 7,  icon: '📅', key: 'nav.adherence',      render: renderAdherence,     group: 'daily' },
  { id: 8,  icon: '📈', key: 'nav.insights',       render: renderInsights,      group: 'daily' },
  { id: 12, icon: '🧬', key: 'nav.metabolic',      render: renderMetabolicLab,   group: 'daily' },
  { id: 9,  icon: '📞', key: 'nav.communications', render: renderCommunications, group: 'clinic' },
  { id: 10, icon: '👨‍⚕️', key: 'nav.doctor',        render: renderDoctor,        group: 'clinic' },
  { id: 11, icon: '🔍', key: 'nav.observability',  render: renderObservability, group: 'clinic' },
  { id: 13, icon: '🔒', key: 'nav.privacy',        render: renderPrivacy,       group: 'account' },
];

const GROUP_LABELS = {
  overview: { en: 'Overview',        hi: 'अवलोकन' },
  plan:     { en: 'Build your plan', hi: 'अपनी योजना बनाएँ' },
  daily:    { en: 'Every day',       hi: 'रोज़मर्रा' },
  clinic:   { en: 'Clinic tools',    hi: 'क्लिनिक टूल' },
  account:  { en: 'Your account',    hi: 'आपका खाता' },
};

/**
 * Clinic tools (reminder console, doctor view with a patient-id box, system
 * health) were in every patient's sidebar. They are shown to clinicians and
 * admins only; the server enforces the same rule on the routes.
 */
function isClinician() {
  const role = getCurrentUser()?.role;
  return role === 'clinician' || role === 'admin';
}

function visibleSteps() {
  return STEPS.filter((step) => step.group !== 'clinic' || isClinician());
}

/* ── Theme ─────────────────────────────────────────────────────────── */

const THEME_KEY = 'aiDietitian.theme';

function getTheme() {
  try { return localStorage.getItem(THEME_KEY) || 'light'; } catch { return 'light'; }
}

function applyTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  try { localStorage.setItem(THEME_KEY, theme); } catch { /* private mode */ }
}

/* ── Sidebar ───────────────────────────────────────────────────────── */

function initSidebar() {
  const nav = document.getElementById('sidebarNav');
  if (!nav) return;
  nav.innerHTML = '';
  const lang = getUILanguage();

  if (!isAuthenticated()) {
    const loginCard = document.createElement('div');
    loginCard.style.cssText = 'padding:14px 10px;text-align:center;color:var(--text-muted);font-size:0.875rem;';
    loginCard.innerHTML = `
      <p style="margin-bottom:12px;">Sign in to access your dashboard, daily targets, and personal AI Coach.</p>
      <button type="button" id="sidebarLoginPromptBtn" class="btn btn-primary btn-sm" style="width:100%;">
        Sign In / Sign Up
      </button>
    `;
    loginCard.querySelector('#sidebarLoginPromptBtn').addEventListener('click', () => {
      renderCurrentStep();
      closeDrawer();
    });
    nav.appendChild(loginCard);
    return;
  }

  const user = getCurrentUser();
  if (user) {
    const userBox = document.createElement('div');
    userBox.className = 'sidebar-user-box';
    userBox.style.cssText = 'margin-bottom:14px;padding:10px 12px;background:var(--bg-subtle);border-radius:var(--radius-sm);border:1px solid var(--border-subtle);display:flex;align-items:center;justify-content:space-between;gap:8px;';
    const initial = (user.name || user.email || 'U').charAt(0).toUpperCase();
    userBox.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;overflow:hidden;min-width:0;">
        <span style="display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;background:var(--primary);color:#fff;border-radius:50%;font-weight:bold;font-size:14px;flex-shrink:0;">
          ${initial}
        </span>
        <div style="overflow:hidden;min-width:0;">
          <div style="font-weight:600;font-size:0.875rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${escapeHtml(user.name || '')}">
            ${escapeHtml(user.name || 'User')}
          </div>
          <div style="font-size:0.75rem;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${escapeHtml(user.email || '')}">
            ${escapeHtml(user.email || '')}
          </div>
        </div>
      </div>
      <button type="button" id="sidebarLogoutBtn" style="background:none;border:1px solid var(--danger);color:var(--danger);padding:3px 8px;border-radius:6px;font-size:0.75rem;cursor:pointer;flex-shrink:0;font-weight:600;">
        ${t('nav.logout') || 'Logout'}
      </button>
    `;
    userBox.querySelector('#sidebarLogoutBtn').addEventListener('click', () => {
      handleLogout();
      closeDrawer();
    });
    nav.appendChild(userBox);
  }

  let currentGroup = null;
  for (const step of visibleSteps()) {
    if (step.group !== currentGroup) {
      currentGroup = step.group;
      const heading = document.createElement('div');
      heading.className = 'nav-group-label';
      heading.textContent = (GROUP_LABELS[currentGroup] && GROUP_LABELS[currentGroup][lang]) || GROUP_LABELS[currentGroup]?.en || currentGroup;
      nav.appendChild(heading);
    }
    const btn = document.createElement('button');
    btn.className = step.id === state.step ? 'active' : '';
    btn.innerHTML = `<span class="nav-icon" aria-hidden="true">${step.icon}</span>
                     <span class="nav-text">${t(step.key)}</span>`;
    btn.setAttribute('aria-current', step.id === state.step ? 'page' : 'false');
    btn.addEventListener('click', () => { goToStep(step.id); closeDrawer(); });
    nav.appendChild(btn);
  }
}

/* ── Mobile drawer ─────────────────────────────────────────────────── */

function openDrawer() {
  document.body.classList.add('drawer-open');
  document.getElementById('navScrim')?.removeAttribute('hidden');
}

function closeDrawer() {
  document.body.classList.remove('drawer-open');
  document.getElementById('navScrim')?.setAttribute('hidden', '');
}

/* ── Navigation ────────────────────────────────────────────────────── */

export function goToStep(id) {
  state.step = id;
  initSidebar();
  renderCurrentStep();
  window.scrollTo({ top: 0, behavior: 'smooth' });
  const main = document.getElementById('contentArea');
  if (main) main.focus({ preventScroll: true });
}

window.__goToStep = goToStep;

export async function handleLogout() {
  // Tell the server first. This used to clear local state only — which is how
  // "logout" could leave a valid token behind for the rest of its life. The
  // endpoint now revokes this session's token and clears the session cookie;
  // if the call fails we still clear locally, because the user asked to be
  // signed out of this browser and that part is ours to honour.
  try {
    await postJSON('/api/auth/logout', {}, { throwOnError: true, silent: true });
  } catch (err) {
    console.warn('[auth] logout call failed; clearing this browser anyway:', err);
  }
  clearAuthSession();
  state.step = 0;
  state.userId = getUserId();
  state.healthProfile = {};
  state.preferenceProfile = {};
  state.nutrientResponse = null;
  state.mealPlanResponse = null;
  state.chatMessages = [];
  renderChrome();
  initSidebar();
  renderCurrentStep();
}

function renderCurrentStep() {
  const root = document.getElementById('contentArea');
  if (!root) return;
  root.innerHTML = '';

  if (!isAuthenticated()) {
    renderAuth(root, (user) => {
      state.userId = user.id;
      renderChrome();
      initSidebar();
      if (!user.onboarding_completed) {
        renderOnboarding(root, () => {
          goToStep(0);
        });
      } else {
        needsConsentReview().then((needed) => goToStep(needed ? PRIVACY_STEP : 0));
      }
    });
    return;
  }

  const user = getCurrentUser();
  if (user && !user.onboarding_completed && state.step !== 1) {
    renderOnboarding(root, () => {
      goToStep(0);
    });
    return;
  }

  const stepDef = visibleSteps().find((s) => s.id === state.step);
  if (stepDef && typeof stepDef.render === 'function') {
    try {
      stepDef.render(root);
    } catch (err) {
      console.error('Step render failed:', err);
      root.innerHTML = `<div class="alert alert-danger">
        This section could not be displayed: ${escapeHtml(err.message)}
      </div>`;
    }
  } else {
    root.innerHTML = '<p style="color:var(--text-muted)">Section not found.</p>';
  }
}

/* ── Wizard stepper ────────────────────────────────────────────────── */

export function renderWizardStepper(root, current) {
  const labels = [
    t('wizard.profile'), t('wizard.preferences'), t('wizard.nutrients'),
    t('wizard.mealplan'), t('wizard.grocery'),
  ];
  const container = document.createElement('div');
  container.className = 'stepper-container';
  container.setAttribute('role', 'list');

  labels.forEach((label, i) => {
    const stepNum = i + 1;
    const item = document.createElement('button');
    item.type = 'button';
    item.className = 'step-item';
    item.setAttribute('role', 'listitem');
    if (stepNum === current) item.classList.add('active');
    else if (stepNum < current) item.classList.add('done');
    // Completed steps are clickable — going back to fix a typo shouldn't mean
    // hunting through the sidebar.
    if (stepNum < current) item.addEventListener('click', () => goToStep(stepNum));
    else item.disabled = stepNum > current;

    item.innerHTML = `
      <span class="step-icon">${stepNum < current ? '✓' : stepNum}</span>
      <span class="step-label">${label}</span>`;
    container.appendChild(item);

    if (i < labels.length - 1) {
      const line = document.createElement('span');
      line.className = `step-line${stepNum < current ? ' filled' : ''}`;
      container.appendChild(line);
    }
  });

  root.appendChild(container);
}

/* ── Demo Personas Modal ────────────────────────────────────────────── */

async function showDemoPersonaModal() {
  const existing = document.getElementById('demoPersonaModal');
  if (existing) existing.remove();

  const backdrop = document.createElement('div');
  backdrop.id = 'demoPersonaModal';
  backdrop.className = 'modal-backdrop';
  backdrop.innerHTML = `
    <div class="modal-card" style="max-width:680px;width:95%;">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
        <div>
          <h3 style="margin:0;font-size:1.25rem;font-weight:700;display:flex;align-items:center;gap:8px;">
            <span>⚡</span> Demo personas (fictional patients)
          </h3>
          <p style="margin:4px 0 0;font-size:0.825rem;color:var(--text-muted);">
            Instant 1-click clinical profiles pre-seeded with 14-day adherence, glucose models, lab markers & full meal plans.
          </p>
        </div>
        <button type="button" id="closeDemoModalBtn" style="background:none;border:none;font-size:1.4rem;color:var(--text-muted);cursor:pointer;line-height:1;">&times;</button>
      </div>

      <div id="demoPersonasList" style="display:grid;grid-template-columns:repeat(auto-fit, minmax(280px, 1fr));gap:12px;margin:16px 0;">
        <div style="text-align:center;padding:24px;color:var(--text-muted);">Loading personas…</div>
      </div>

      <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:12px;border-top:1px solid var(--border-subtle);">
        <button type="button" id="dismissDemoBtn" class="btn btn-secondary btn-sm">Close</button>
      </div>
    </div>
  `;

  document.body.appendChild(backdrop);

  const close = () => backdrop.remove();
  backdrop.querySelector('#closeDemoModalBtn').addEventListener('click', close);
  backdrop.querySelector('#dismissDemoBtn').addEventListener('click', close);
  backdrop.addEventListener('click', (e) => { if (e.target === backdrop) close(); });

  const listContainer = backdrop.querySelector('#demoPersonasList');

  try {
    const data = await getJSON('/api/demo/personas');
    const personas = (data && data.personas) || [
      {
        key: 'rahul',
        name: 'Rahul Sharma',
        headline: 'Prediabetes & High Triglycerides',
        age: 38,
        gender: 'male',
        diet_type: 'Vegetarian',
        calories: 1850,
        tags: ['HbA1c 6.1%', 'Triglycerides 192', '14-Day Logs', 'Sedentary IT'],
        // No claims that diet undoes disease (CDSCO SaMD guidance; docs/REGULATORY.md).
        bio: '38yo IT professional working with his doctor on prediabetes and high triglycerides, using low-GI Indian vegetarian meals.'
      },
      {
        key: 'ananya',
        name: 'Ananya Sen',
        headline: 'High-Performance Vegan Athlete',
        age: 27,
        gender: 'female',
        diet_type: 'Vegan',
        calories: 2300,
        tags: ['120g Plant Protein', '30+ Plants/Wk', 'Clean B12/Iron', 'CrossFit'],
        bio: '27yo marathoner optimizing gut microbiome diversity and complete amino-acid profiling on a 100% plant-based diet.'
      },
      {
        key: 'sunita',
        name: 'Sunita Patel',
        headline: 'Active Aging & Osteopenia Management',
        age: 64,
        gender: 'female',
        diet_type: 'Vegetarian',
        calories: 1650,
        tags: ['Calcium 1200mg', 'Vit D3 800IU', 'Low Sodium DASH', 'Post-Menopausal'],
        bio: '64yo retired educator managing bone density, blood pressure and joint mobility with anti-inflammatory Indian spices.'
      }
    ];

    listContainer.innerHTML = '';
    personas.forEach((p) => {
      const card = document.createElement('div');
      card.style.cssText = 'border:1px solid var(--border-subtle);border-radius:10px;padding:14px;background:var(--bg-subtle);display:flex;flex-direction:column;justify-content:space-between;transition:all 0.2s ease;';
      card.innerHTML = `
        <div>
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;">
            <strong style="font-size:1rem;color:var(--text-heading);">${escapeHtml(p.name)}</strong>
            <span style="font-size:0.75rem;padding:2px 8px;border-radius:12px;background:var(--primary-subtle);color:var(--primary);font-weight:600;">
              ${escapeHtml(p.diet_type)}
            </span>
          </div>
          <div style="font-size:0.8rem;color:var(--primary);font-weight:600;margin-bottom:6px;">
            ${escapeHtml(p.headline)}
          </div>
          <p style="font-size:0.775rem;color:var(--text-muted);margin:0 0 10px;line-height:1.4;">
            ${escapeHtml(p.bio || '')}
          </p>
          <div style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:12px;">
            ${(p.tags || []).map(tag => `<span style="font-size:0.7rem;padding:1px 6px;border-radius:4px;background:var(--bg-card);border:1px solid var(--border-subtle);color:var(--text-muted);">${escapeHtml(tag)}</span>`).join('')}
          </div>
        </div>
        <button type="button" class="btn btn-primary btn-sm activate-persona-btn" data-key="${escapeHtml(p.key)}" style="width:100%;display:flex;align-items:center;justify-content:center;gap:6px;">
          <span>⚡</span> Activate ${escapeHtml(p.name.split(' ')[0])}
        </button>
      `;

      card.querySelector('.activate-persona-btn').addEventListener('click', async (e) => {
        const btn = e.currentTarget;
        const key = btn.dataset.key;
        btn.disabled = true;
        btn.textContent = 'Activating…';

        try {
          const res = await postJSON('/api/demo/activate', { persona_key: key });
          if (res && res.status === 'success') {
            setAuthSession(res.access_token, res.user);
            state.userId = res.user.id;
            state.healthProfile = res.user.health_profile || {};
            state.preferenceProfile = res.user.preference_profile || {};
            state.nutrientResponse = null;
            state.mealPlanResponse = null;
            toast.success(`Active persona: ${res.persona.name}. 14-day clinical records ready!`);
            close();
            renderChrome();
            initSidebar();
            goToStep(0);
          } else {
            toast.error('Failed to activate demo persona.');
            btn.disabled = false;
            btn.textContent = `Activate ${p.name.split(' ')[0]}`;
          }
        } catch (err) {
          toast.error('Demo activation failed: ' + (err.message || 'Server error'));
          btn.disabled = false;
          btn.textContent = `Activate ${p.name.split(' ')[0]}`;
        }
      });

      listContainer.appendChild(card);
    });
  } catch (err) {
    listContainer.innerHTML = `<div class="alert alert-danger" style="grid-column:1/-1;">Could not load personas: ${escapeHtml(err.message)}</div>`;
  }
}

/* ── Header controls ───────────────────────────────────────────────── */

function initHeaderControls() {
  const host = document.getElementById('headerControls');
  if (!host) return;
  host.innerHTML = '';

  const sizeBtn = document.createElement('button');
  sizeBtn.type = 'button';
  sizeBtn.className = 'icon-btn';
  sizeBtn.textContent = 'A+';
  sizeBtn.title = 'Change text size';
  sizeBtn.setAttribute('aria-label', 'Change text size');
  sizeBtn.addEventListener('click', cycleTextSize);
  host.appendChild(sizeBtn);

  // 1. Demo persona switcher — only where the deployment enables demos. It was
  //    shown to everyone, and one click replaced a real user's session with a
  //    seeded account. Added asynchronously so the header never waits on it.
  getJSON('/api/demo/status', { silent: true, timeout: 5000 }).then((res) => {
    if (!res?.enabled || host.querySelector('.demo-pill-btn')) return;
    const demoBtn = document.createElement('button');
    demoBtn.type = 'button';
    demoBtn.className = 'demo-pill-btn';
    demoBtn.innerHTML = `<span>⚡</span><span>Demo Mode</span>`;
    demoBtn.title = 'Try the app with a fictional sample patient';
    demoBtn.addEventListener('click', showDemoPersonaModal);
    host.prepend(demoBtn);
  });

  if (isAuthenticated()) {
    const user = getCurrentUser() || {};
    const initial = (user.name || user.email || 'U').charAt(0).toUpperCase();
    const shortName = user.name ? user.name.split(' ')[0] : (user.email ? user.email.split('@')[0] : 'User');
    
    const userBadge = document.createElement('div');
    userBadge.className = 'user-account-badge';
    userBadge.style.cssText = 'display:flex;align-items:center;gap:6px;padding:3px 10px;background:var(--bg-card);border:1px solid var(--border-subtle);border-radius:20px;font-size:0.825rem;';
    userBadge.innerHTML = `
      <span style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;background:var(--primary);color:#fff;border-radius:50%;font-weight:bold;font-size:11px;">
        ${initial}
      </span>
      <span style="font-weight:600;max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escapeHtml(user.email || '')}">
        ${escapeHtml(shortName)}
      </span>
      <button type="button" id="headerLogoutBtn" style="background:none;border:none;color:var(--danger);cursor:pointer;padding:2px 4px;font-size:12px;font-weight:600;margin-left:2px;" title="Logout">
        🚪 <span style="text-decoration:underline;">${t('nav.logout') || 'Logout'}</span>
      </button>
    `;
    userBadge.querySelector('#headerLogoutBtn').addEventListener('click', handleLogout);
    host.appendChild(userBadge);
  }

  const langWrap = document.createElement('div');
  langWrap.className = 'ui-lang-toggle';
  langWrap.setAttribute('role', 'radiogroup');
  langWrap.setAttribute('aria-label', 'Interface language');
  const currentLang = getUILanguage();
  langWrap.innerHTML = UI_LANGUAGES.map((l) => `
    <button type="button" role="radio" aria-checked="${l.code === currentLang}"
            class="ui-lang-btn${l.code === currentLang ? ' active' : ''}"
            data-code="${l.code}">${l.label}</button>`).join('');
  langWrap.addEventListener('click', (e) => {
    const btn = e.target.closest('.ui-lang-btn');
    if (!btn || btn.dataset.code === getUILanguage()) return;
    setUILanguage(btn.dataset.code);
    renderChrome();
    initSidebar();
    renderCurrentStep();
  });
  host.appendChild(langWrap);

  const themeBtn = document.createElement('button');
  themeBtn.className = 'icon-btn theme-toggle';
  themeBtn.type = 'button';
  const setThemeIcon = () => {
    const dark = getTheme() === 'dark';
    themeBtn.textContent = dark ? '☀️' : '🌙';
    themeBtn.title = dark ? 'Switch to light mode' : 'Switch to dark mode';
    themeBtn.setAttribute('aria-label', themeBtn.title);
  };
  setThemeIcon();
  themeBtn.addEventListener('click', () => {
    applyTheme(getTheme() === 'dark' ? 'light' : 'dark');
    setThemeIcon();
    renderCurrentStep();   // Plotly charts need re-drawing for the new palette
  });
  host.appendChild(themeBtn);
}

/** Re-render every piece of static chrome in the current language. */
function renderChrome() {
  const lang = getUILanguage();
  document.documentElement.setAttribute('lang', lang);
  const set = (id, text) => {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  };
  set('heroTitle', t('app.title'));
  set('heroSubtitle', t('app.subtitle'));
  set('sidebarTitle', `🥗 ${t('app.title')}`);
  set('sidebarDisclaimer', `⚕️ ${t('app.disclaimer')}`);
  set('brandTitle', t('app.title'));
  set('offlineText', t('common.offline'));
  const skip = document.querySelector('.skip-link');
  if (skip) skip.textContent = t('common.skipToContent');
  initHeaderControls();
}

/* ── Init ──────────────────────────────────────────────────────────── */

applyTheme(getTheme());
renderChrome();
initSidebar();
renderCurrentStep();
warmUpVoices();
restoreSession();

/**
 * Re-establish the session from the HttpOnly cookie after a reload.
 *
 * The access token is no longer kept in localStorage (audit item 18), so this
 * page starts with no token in memory — the cookie is what carries the session.
 * The cached user record in localStorage is a convenience for the first paint,
 * not proof of anything, so ask the server who the caller actually is: a 401
 * means the cookie is gone or expired and the cached record is stale, and
 * showing a signed-in interface on top of a dead session would just produce a
 * screen full of failed requests.
 */
/**
 * The saved profile and freshly computed targets. Nothing loaded these after
 * a reload, so the dashboard fell back to 2000 kcal and a BMI computed from
 * 170 cm / 70 kg, and other steps posted an empty profile and got a 422.
 */
export async function loadSavedProfile() {
  const saved = await getJSON('/api/profile', { silent: true });
  if (!saved) return;
  if (saved.health_profile) state.healthProfile = saved.health_profile;
  if (saved.preference_profile) state.preferenceProfile = saved.preference_profile;
  if (saved.nutrients) state.nutrientResponse = saved.nutrients;
}

/**
 * Accounts created before itemised consent existed (or before a new notice
 * version) are taken to the privacy screen once to review their choices
 * (DPDP Act 2023 s.6; notice changes need fresh consent).
 */
const PRIVACY_STEP = 13;
async function needsConsentReview() {
  const view = await getJSON('/api/me/consents', { silent: true });
  return Boolean(view && view.needs_consent);
}

async function restoreSession() {
  if (!isAuthenticated()) return;
  const me = await getJSON('/api/auth/me', { silent: true });
  if (me && me.id) {
    setAuthSession(null, me);
    await loadSavedProfile();
    if (me.onboarding_completed && await needsConsentReview()) state.step = PRIVACY_STEP;
    renderChrome();
    initSidebar();
    renderCurrentStep();
    return;
  }
  clearAuthSession();
  renderChrome();
  initSidebar();
  renderCurrentStep();
}

/* ── Connection state ──────────────────────────────────────────────── */

function updateConnectionBanner() {
  const banner = document.getElementById('offlineBanner');
  if (!banner) return;
  const offline = !navigator.onLine;
  banner.hidden = !offline;
  const text = document.getElementById('offlineText');
  if (text) text.textContent = t('common.offline');
}

/* ── Charts, offline shell, text size ──────────────────────────────── */

// Pages with charts are redrawn once Plotly has loaded in the background.
const CHART_STEPS = new Set([0, 3, 7, 8, 9, 11, 12]);
window.addEventListener('plotly-ready', () => {
  if (CHART_STEPS.has(state.step) && isAuthenticated()) renderCurrentStep();
});
// Announced from here rather than an inline onload attribute, which the
// Content-Security-Policy blocks. If Plotly arrived first, charts drew already.
if (typeof window.Plotly === 'undefined') {
  document.getElementById('plotlyScript')?.addEventListener('load',
    () => window.dispatchEvent(new Event('plotly-ready')), { once: true });
}

if ('serviceWorker' in navigator && window.isSecureContext) {
  navigator.serviceWorker.register('sw.js').catch((err) => console.warn('Service worker not registered:', err));
}

// Larger text for people who need it (many users read on small phones;
// older users especially). Remembered per device.
const TEXT_SIZES = ['100%', '112.5%', '125%'];
const TEXT_SIZE_KEY = 'aiDietitian.textSize';
function applyTextSize(index) {
  const i = Math.max(0, Math.min(TEXT_SIZES.length - 1, index));
  document.documentElement.style.fontSize = TEXT_SIZES[i];
  try { localStorage.setItem(TEXT_SIZE_KEY, String(i)); } catch { /* private mode */ }
  return i;
}
let textSizeIndex = (() => {
  try { return applyTextSize(Number(localStorage.getItem(TEXT_SIZE_KEY) || 0)); } catch { return 0; }
})();
export function cycleTextSize() {
  textSizeIndex = applyTextSize((textSizeIndex + 1) % TEXT_SIZES.length);
}

window.addEventListener('online', updateConnectionBanner);
window.addEventListener('offline', updateConnectionBanner);
updateConnectionBanner();

document.getElementById('navToggle')?.addEventListener('click', () => {
  if (document.body.classList.contains('drawer-open')) closeDrawer();
  else openDrawer();
});
document.getElementById('navScrim')?.addEventListener('click', closeDrawer);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeDrawer();
});

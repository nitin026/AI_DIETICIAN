// src/steps/step7-adherence.js
import { postJSON, getJSON, escapeHtml, toast } from '../api.js';
import { state } from '../state.js';
import { t, getUILanguage } from '../i18n.js';
import { emptyState, errorState, busyButton, skeleton, sectionHeader, formatDate, chartTheme, PLOTLY_CONFIG, todayIST, isoDateIST } from '../ui.js';
import { attachVoiceInput } from '../voice-input.js';
import { renderFoodLogCard } from '../food-log-card.js';

const MEALS = [
  { key: 'breakfast',         icon: '🌅', labelKey: 'meal.breakfast' },
  { key: 'mid_morning_snack', icon: '🍵', labelKey: 'meal.midMorning' },
  { key: 'lunch',             icon: '🍛', labelKey: 'meal.lunch' },
  { key: 'evening_snack',     icon: '☕', labelKey: 'meal.eveningSnack' },
  { key: 'dinner',            icon: '🌙', labelKey: 'meal.dinner' },
];

const STATUSES = [
  { key: 'completed', icon: '✅', labelKey: 'adh.completed' },
  { key: 'partial',   icon: '🍽️', labelKey: 'adh.partial' },
  { key: 'skipped',   icon: '⛔', labelKey: 'adh.skipped' },
];

const MOODS = [
  { key: 'low', icon: '😞' }, { key: 'okay', icon: '😐' },
  { key: 'good', icon: '🙂' }, { key: 'great', icon: '😄' },
];

export function renderAdherence(root) {
  const today = todayIST();

  root.innerHTML = `
    <h2 class="step-header">📅 ${escapeHtml(t('adh.title'))}</h2>
    <p class="step-description">${escapeHtml(t('adh.description'))}</p>

    <div id="foodLogHost"></div>

    <div class="section-card">
      ${sectionHeader('📝', t('adh.logToday'),
        `<input type="date" id="adhDate" value="${today}" max="${today}" class="date-inline" />`)}

      <div class="form-group">
        <label>${escapeHtml(t('adh.mealType'))}</label>
        <div class="choice-grid choice-grid-tight" id="adhMeal" role="radiogroup">
          ${MEALS.map((m, i) => `
            <button type="button" role="radio" aria-checked="${i === 0}"
                    class="choice-card compact${i === 0 ? ' active' : ''}" data-val="${m.key}">
              <span class="choice-icon">${m.icon}</span>
              <span class="choice-label">${escapeHtml(t(m.labelKey))}</span>
            </button>`).join('')}
        </div>
      </div>

      <div class="form-group">
        <label>${escapeHtml(t('adh.status'))}</label>
        <div class="choice-grid choice-grid-tight" id="adhStatus" role="radiogroup">
          ${STATUSES.map((s, i) => `
            <button type="button" role="radio" aria-checked="${i === 0}"
                    class="choice-card compact${i === 0 ? ' active' : ''}" data-val="${s.key}">
              <span class="choice-icon">${s.icon}</span>
              <span class="choice-label">${escapeHtml(t(s.labelKey))}</span>
            </button>`).join('')}
        </div>
      </div>

      <!-- Water is counted in glasses, not millilitres. Nobody knows what
           2000 ml looks like; everybody knows what eight glasses looks like. -->
      <div class="form-group">
        <label>${escapeHtml(t('adh.water'))}</label>
        <div class="counter-row">
          <button type="button" class="icon-btn" id="waterMinus" aria-label="Less water">−</button>
          <div class="counter-display">
            <span class="counter-value" id="waterGlasses">0</span>
            <span class="counter-unit">${escapeHtml(t('adh.glasses'))} · <span id="waterMl">0</span> ml</span>
          </div>
          <button type="button" class="icon-btn" id="waterPlus" aria-label="More water">+</button>
        </div>
        <div class="glass-row" id="glassRow" aria-hidden="true"></div>
      </div>

      <div class="form-row form-row-2">
        <div class="form-group">
          <label for="adhSleep">${escapeHtml(t('adh.sleep'))}</label>
          <input type="number" id="adhSleep" step="0.5" min="0" max="16" inputmode="decimal" placeholder="—" />
        </div>
        <div class="form-group">
          <label for="adhWeight">${escapeHtml(t('adh.weight'))} (kg)</label>
          <input type="number" id="adhWeight" step="0.1" min="0" inputmode="decimal"
                 placeholder="${escapeHtml(String(state.healthProfile?.weight_kg ?? ''))}" />
        </div>
      </div>

      <div class="form-group">
        <label>${escapeHtml(t('adh.mood'))}</label>
        <div class="mood-row" id="adhMood" role="radiogroup">
          ${MOODS.map((m) => `
            <button type="button" role="radio" aria-checked="${m.key === 'good'}"
                    class="mood-btn${m.key === 'good' ? ' active' : ''}"
                    data-val="${m.key}" aria-label="${m.key}">${m.icon}</button>`).join('')}
        </div>
      </div>

      <div class="form-group">
        <label for="adhDigestion">${escapeHtml(t('adh.digestion'))}</label>
        <select id="adhDigestion">
          <option value="comfortable">Comfortable · आराम से</option>
          <option value="heavy">Heavy · भारी</option>
          <option value="acidic">Acidity · एसिडिटी</option>
          <option value="bloated">Bloated · पेट फूला</option>
        </select>
      </div>

      <div class="form-group">
        <label for="adhNotes">${escapeHtml(t('adh.notes'))}
          <span class="label-hint">${escapeHtml(t('common.speakOrType'))}</span></label>
        <textarea id="adhNotes" rows="2" placeholder="e.g. Ate outside, roti instead of rice"></textarea>
      </div>

      <button class="btn btn-primary btn-block" id="adhSave">${escapeHtml(t('adh.save'))}</button>
    </div>

    <div class="section-card">
      ${sectionHeader('📈', t('adh.history'))}
      <div id="adhHistory"></div>
    </div>
  `;

  attachVoiceInput(root.querySelector('#adhNotes'));
  renderFoodLogCard(root.querySelector('#foodLogHost'), { onLogged: () => loadHistory() });

  /* ── Segmented pickers ─────────────────────────────────────────── */

  const pick = (containerId) => {
    const c = root.querySelector(`#${containerId}`);
    c.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-val]');
      if (!btn) return;
      c.querySelectorAll('[data-val]').forEach((b) => {
        b.classList.toggle('active', b === btn);
        b.setAttribute('aria-checked', b === btn ? 'true' : 'false');
      });
    });
    return () => c.querySelector('.active')?.dataset.val;
  };
  const getMeal = pick('adhMeal');
  const getStatus = pick('adhStatus');
  const getMood = pick('adhMood');

  /* ── Water counter ─────────────────────────────────────────────── */

  // Starts at 0 and is sent only if changed. Every meal log used to carry 8
  // glasses and 7 h of sleep, so five logs added up to 10 litres of water.
  let glasses = 0;
  const ML_PER_GLASS = 250;
  const glassRow = root.querySelector('#glassRow');

  function renderWater() {
    root.querySelector('#waterGlasses').textContent = String(glasses);
    root.querySelector('#waterMl').textContent = String(glasses * ML_PER_GLASS);
    glassRow.innerHTML = Array.from({ length: Math.max(glasses, 8) }, (_, i) =>
      `<span class="glass${i < glasses ? ' filled' : ''}">${i < glasses ? '💧' : '○'}</span>`).join('');
  }
  root.querySelector('#waterPlus').addEventListener('click', () => {
    glasses = Math.min(20, glasses + 1); renderWater();
  });
  root.querySelector('#waterMinus').addEventListener('click', () => {
    glasses = Math.max(0, glasses - 1); renderWater();
  });
  renderWater();

  /* ── Save ──────────────────────────────────────────────────────── */

  root.querySelector('#adhSave').addEventListener('click', async (e) => {
    const restore = busyButton(e.currentTarget, t('common.loading'));
    try {
      const sleep = root.querySelector('#adhSleep').value;
      const saved = await postJSON('/adherence', {
        user_id: state.userId,
        date: root.querySelector('#adhDate').value,
        meal_type: getMeal(),
        status: getStatus(),
        water_ml: glasses > 0 ? glasses * ML_PER_GLASS : null,
        sleep_hours: sleep === '' ? null : Number(sleep),
        weight_kg: Number(root.querySelector('#adhWeight').value) || null,
        mood: getMood(),
        digestion: root.querySelector('#adhDigestion').value,
        notes: root.querySelector('#adhNotes').value.trim(),
      }, { userId: state.userId });
      // postJSON returns null on failure (and has shown the error); "Saved"
      // used to appear regardless.
      if (!saved) return;

      toast.success(t('adh.saved'));
      root.querySelector('#adhNotes').value = '';
      loadHistory();
    } catch (err) {
      toast.error(err.message);
    } finally {
      restore();
    }
  });

  /* ── History ───────────────────────────────────────────────────── */

  loadHistory();

  async function loadHistory() {
    const host = root.querySelector('#adhHistory');
    host.innerHTML = skeleton('metrics', 3);

    try {
      const data = await getJSON(`/adherence/${encodeURIComponent(state.userId)}`,
        { userId: state.userId });
      const logs = data.logs || data.adherence_logs || (Array.isArray(data) ? data : []);

      if (!logs.length) {
        host.innerHTML = emptyState({
          icon: '📈', title: t('adh.empty'), body: t('adh.emptyBody'),
        });
        return;
      }

      // Collapse to one score per day: completed 100, partial 50, skipped 0.
      const byDate = {};
      logs.forEach((l) => {
        const d = String(l.date || '').slice(0, 10);
        if (!d) return;
        const score = l.status === 'completed' ? 100 : l.status === 'partial' ? 50 : 0;
        (byDate[d] ||= []).push(score);
      });
      const dates = Object.keys(byDate).sort();
      const scores = dates.map((d) =>
        byDate[d].reduce((a, b) => a + b, 0) / byDate[d].length);
      const avg = scores.reduce((a, b) => a + b, 0) / scores.length;

      // A streak is consecutive calendar days ending today or yesterday —
      // counting logged days regardless of gaps would overstate it.
      const streak = computeStreak(dates);

      const lang = getUILanguage();
      host.innerHTML = `
        <div class="metrics-row">
          <div class="metric-card ${streak >= 3 ? 'success' : 'primary'}">
            <div class="metric-value">${streak}<span class="metric-unit">🔥</span></div>
            <div class="metric-label">${escapeHtml(t('adh.streak'))}</div>
          </div>
          <div class="metric-card ${avg >= 80 ? 'success' : avg >= 50 ? 'warning' : 'danger'}">
            <div class="metric-value">${Math.round(avg)}<span class="metric-unit">%</span></div>
            <div class="metric-label">${escapeHtml(t('adh.avgScore'))}</div>
          </div>
          <div class="metric-card">
            <div class="metric-value">${dates.length}</div>
            <div class="metric-label">${escapeHtml(t('adh.logged'))}</div>
          </div>
        </div>
        <div class="chart-container"><div id="adhChart"></div></div>
        <p class="field-help">${escapeHtml(formatDate(dates[0], lang))} — ${escapeHtml(formatDate(dates[dates.length - 1], lang))}</p>
      `;

      if (typeof Plotly !== 'undefined') {
        const th = chartTheme();
        Plotly.newPlot(root.querySelector('#adhChart'), [{
          x: dates.map((d) => formatDate(d, lang)),
          y: scores,
          type: 'bar',
          marker: {
            color: scores.map((s) => s >= 80 ? '#16a34a' : s >= 50 ? '#d97706' : '#dc2626'),
            line: { width: 0 },
          },
          hovertemplate: '%{x}<br>%{y:.0f}%<extra></extra>',
        }], {
          ...th,
          yaxis: { ...th.yaxis, title: '%', range: [0, 105] },
          xaxis: { ...th.xaxis, tickangle: -35 },
          showlegend: false,
        }, PLOTLY_CONFIG);
      }
    } catch (err) {
      errorState(host, err, loadHistory);
    }
  }

  function computeStreak(sortedDates) {
    const set = new Set(sortedDates);
    const d = new Date();
    // Allow today to be unlogged without breaking a streak earned yesterday.
    if (!set.has(isoDateIST(d))) d.setDate(d.getDate() - 1);
    let n = 0;
    while (set.has(isoDateIST(d))) {
      n += 1;
      d.setDate(d.getDate() - 1);
    }
    return n;
  }
}

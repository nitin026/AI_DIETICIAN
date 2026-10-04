// src/steps/step3-nutrients.js
//
// Shows the derived nutrient targets AND how each one was calculated.
//
// Two fixes worth calling out:
//   1. BUG: the radar chart iterated `resp.nutrient_adequacy` directly, but the
//      backend returns `{overall_score, nutrients:{...}}`. Every lookup missed,
//      so the chart plotted the literal keys "overall_score" and "nutrients"
//      and every micro card fell back to a placeholder. It now reads
//      `.nutrients` correctly.
//   2. Removed nutrients are shown explicitly with the reason, so a user who
//      remembers seeing "Chromium 35 mcg" learns why it is gone rather than
//      assuming the app broke.

import { postJSON, escapeHtml } from '../api.js';
import { state } from '../state.js';
import { showSkeleton, errorState, busyButton, chartTheme, PLOTLY_CONFIG } from '../ui.js';
import { goToStep, renderWizardStepper } from '../main.js';
import { t } from '../i18n.js';

const GROUPS = [
  { key: 'vitamins', icon: '🍊', labelKey: 'nutrients.vitamins', keys: [
    'vitamin_a_mcg', 'vitamin_b1_mg', 'vitamin_b2_mg', 'vitamin_b3_mg',
    'vitamin_b6_mg', 'vitamin_b9_mcg', 'vitamin_b12_mcg', 'vitamin_c_mg',
    'vitamin_d_iu', 'vitamin_e_mg', 'vitamin_k_mcg'] },
  { key: 'minerals', icon: '⛏️', labelKey: 'nutrients.minerals', keys: [
    'calcium_mg', 'iron_mg', 'magnesium_mg', 'zinc_mg', 'selenium_mcg',
    'copper_mg', 'phosphorus_mg', 'iodine_mcg'] },
  { key: 'electrolytes', icon: '⚡', labelKey: 'nutrients.electrolytes', keys: [
    'sodium_mg', 'potassium_mg', 'chloride_mg'] },
  { key: 'fats', icon: '🥜', labelKey: 'nutrients.fats', keys: [
    'omega_3_g', 'omega_6_g', 'choline_mg'] },
];

const LABELS = {
  vitamin_a_mcg: 'Vitamin A', vitamin_b1_mg: 'Vitamin B1', vitamin_b2_mg: 'Vitamin B2',
  vitamin_b3_mg: 'Vitamin B3', vitamin_b6_mg: 'Vitamin B6', vitamin_b9_mcg: 'Folate',
  vitamin_b12_mcg: 'Vitamin B12', vitamin_c_mg: 'Vitamin C', vitamin_d_iu: 'Vitamin D',
  vitamin_e_mg: 'Vitamin E', vitamin_k_mcg: 'Vitamin K', calcium_mg: 'Calcium',
  iron_mg: 'Iron', magnesium_mg: 'Magnesium', zinc_mg: 'Zinc', selenium_mcg: 'Selenium',
  copper_mg: 'Copper', phosphorus_mg: 'Phosphorus', iodine_mcg: 'Iodine',
  sodium_mg: 'Sodium', potassium_mg: 'Potassium', chloride_mg: 'Chloride',
  omega_3_g: 'Omega-3', omega_6_g: 'Omega-6', choline_mg: 'Choline',
};

const METHOD_BADGE = {
  energy_scaled:   { icon: '🔥', cls: 'method-energy' },
  weight_scaled:   { icon: '⚖️', cls: 'method-weight' },
  protein_coupled: { icon: '🥚', cls: 'method-coupled' },
  pufa_coupled:    { icon: '🫒', cls: 'method-coupled' },
  sodium_coupled:  { icon: '🧂', cls: 'method-coupled' },
  calcium_coupled: { icon: '🦴', cls: 'method-coupled' },
  factorial:       { icon: '🧮', cls: 'method-factorial' },
  population_fixed:{ icon: '📋', cls: 'method-fixed' },
};

function fmt(value, unit) {
  if (value === null || value === undefined) return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  const shown = n >= 1000 ? n.toLocaleString('en-IN')
    : n >= 100 ? n.toFixed(0)
    : n >= 10 ? n.toFixed(1)
    : n.toFixed(2).replace(/\.?0+$/, '');
  return `${shown}${unit ? ` ${unit}` : ''}`;
}

export function renderNutrients(root) {
  renderWizardStepper(root, 3);

  const wrapper = document.createElement('div');
  wrapper.innerHTML = `
    <h2 class="step-header">🔬 ${escapeHtml(t('nutrients.title'))}</h2>
    <p class="step-description">${escapeHtml(t('nutrients.description'))}</p>

    <div id="nutrientsLoading"></div>

    <div id="nutrientsContainer" style="display:none;">
      <div class="metrics-row" id="macroMetrics"></div>
      <div class="metrics-row" id="secondaryMetrics"></div>

      <div class="form-row form-row-2">
        <div class="chart-container">
          <h4>🔥 Where your calories come from</h4>
          <div id="caloriePieChart" style="height:300px;"></div>
        </div>
        <div class="chart-container">
          <h4>📊 Nutrient balance</h4>
          <div id="adequacyRadarChart" style="height:300px;"></div>
        </div>
      </div>

      <div class="section-card">
        <h3>🎯 ${escapeHtml(t('nutrients.howCalculated'))}</h3>
        <p class="field-help" id="derivationIntro"></p>
        <div class="tab-bar" id="microTabBar"></div>
        <div id="microTabContents"></div>
      </div>

      <div id="carbQualityCard"></div>
      <div id="alertExpandables"></div>
      <div id="removedCard"></div>

      <div class="btn-group" style="margin-top:1.5rem;">
        <button class="btn btn-secondary" id="backBtn">← ${escapeHtml(t('common.back'))}</button>
        <button class="btn btn-secondary" id="refreshBtn">🔄 ${escapeHtml(t('common.refresh'))}</button>
        <button class="btn btn-primary" id="generateMealPlanBtn">${escapeHtml(t('nutrients.generatePlan'))} →</button>
      </div>
    </div>
  `;
  root.appendChild(wrapper);

  document.getElementById('backBtn').addEventListener('click', () => goToStep(2));
  document.getElementById('refreshBtn').addEventListener('click', loadNutrients);
  document.getElementById('generateMealPlanBtn').addEventListener('click', () => goToStep(4));

  loadNutrients();

  /** Loading placeholder matching the real layout: 4 metrics, then 2 charts. */
  function skeletonShape() {
    return `
      <div class="sk-wrap sk-grid" role="status" aria-live="polite" aria-busy="true">
        <span class="sr-only">${escapeHtml(t('nutrients.calculating'))}</span>
        ${'<div class="sk sk-metric"><div class="sk-line w40"></div><div class="sk-line w70"></div></div>'.repeat(4)}
      </div>
      <div class="form-row form-row-2" style="margin-top:1rem;">
        <div class="sk sk-chart"></div>
        <div class="sk sk-chart"></div>
      </div>`;
  }

  async function loadNutrients() {
    const loadingEl = document.getElementById('nutrientsLoading');
    if (loadingEl) {
      loadingEl.style.display = 'block';
      loadingEl.innerHTML = skeletonShape();
    }
    const contEl = document.getElementById('nutrientsContainer');
    if (contEl) contEl.style.display = 'none';

    try {
      const resp = await postJSON('/predict-nutrients', {
        health_profile: state.healthProfile,
        preference_profile: state.preferenceProfile || null,
      });
      if (!resp) throw new Error('No response from the server.');
      state.nutrientResponse = resp;
      display(resp);
    } catch (e) {
      errorState(document.getElementById('nutrientsLoading'), e, loadNutrients);
    }
  }

  function display(resp) {
    document.getElementById('nutrientsLoading').style.display = 'none';
    document.getElementById('nutrientsContainer').style.display = 'block';

    const targets = resp.daily_targets || {};
    const derivations = resp.derivations || {};
    // FIX: the payload is {overall_score, nutrients:{...}} — the old code
    // indexed the wrapper object, so every lookup silently returned undefined.
    const adequacy = (resp.nutrient_adequacy && resp.nutrient_adequacy.nutrients) || {};

    document.getElementById('macroMetrics').innerHTML = `
      ${metricCard('primary', fmt(targets.calories), 'kcal', t('nutrients.calories'))}
      ${metricCard('success', fmt(targets.protein_g), 'g', t('nutrients.protein'))}
      ${metricCard('warning', fmt(targets.carbs_g), 'g', t('nutrients.carbs'))}
      ${metricCard('danger', fmt(targets.fat_g), 'g', t('nutrients.fat'))}
    `;

    document.getElementById('secondaryMetrics').innerHTML = `
      ${metricCard('', fmt(targets.fiber_g), 'g', t('nutrients.fiber'))}
      ${metricCard('', (Number(targets.water_ml) / 1000).toFixed(1), 'L', t('nutrients.water'))}
      ${metricCard('', resp.bmr ? Math.round(resp.bmr) : '—', 'kcal', t('nutrients.bmr'))}
      ${metricCard('', resp.bmi ?? '—', '', t('nutrients.bmi'))}
    `;

    document.getElementById('derivationIntro').textContent =
      `Calculated for ${state.healthProfile.weight_kg} kg, ${Math.round(targets.calories)} kcal/day`
      + `${resp.bmr_equation ? ` · ${resp.bmr_equation}` : ''}. `
      + 'Tap any nutrient to see its formula and source.';

    drawCharts(targets, adequacy);
    drawTabs(targets, derivations);
    drawCarbQuality(resp.carbohydrate_quality);
    drawAlerts(resp);
    drawRemoved(resp.removed_nutrients);
  }

  function metricCard(cls, value, unit, label) {
    return `
      <div class="metric-card ${cls}">
        <div class="metric-value">${escapeHtml(String(value))}<span class="metric-unit">${escapeHtml(unit)}</span></div>
        <div class="metric-label">${escapeHtml(label)}</div>
      </div>`;
  }

  function drawCharts(targets, adequacy) {
    if (typeof Plotly === 'undefined') return;
    const theme = chartTheme();
    const fontColor = theme.font.color;
    const grid = theme.xaxis.gridcolor;

    Plotly.newPlot('caloriePieChart', [{
      values: [
        (targets.protein_g || 0) * 4,
        (targets.carbs_g || 0) * 4,
        (targets.fat_g || 0) * 9,
      ],
      labels: [t('nutrients.protein'), t('nutrients.carbs'), t('nutrients.fat')],
      type: 'pie',
      marker: { colors: ['#16a34a', '#f59e0b', '#ef4444'] },
      textinfo: 'percent+label',
      hole: 0.45,
    }], {
      paper_bgcolor: 'transparent', plot_bgcolor: 'transparent',
      font: { color: fontColor, family: 'Inter, sans-serif' },
      margin: { t: 20, b: 20, l: 20, r: 20 }, showlegend: false,
    }, PLOTLY_CONFIG);

    const priority = ['iron_mg', 'calcium_mg', 'vitamin_b12_mcg', 'vitamin_d_iu',
      'zinc_mg', 'vitamin_a_mcg', 'vitamin_c_mg', 'magnesium_mg', 'vitamin_b9_mcg',
      'potassium_mg'];
    const labels = [], values = [];
    priority.forEach((k) => {
      // Unassessed nutrients (nothing logged) have a null score; plotting
      // them would draw a zero the user never measured.
      if (adequacy[k] && Number.isFinite(adequacy[k].score)) {
        labels.push(LABELS[k] || k); values.push(adequacy[k].score);
      }
    });
    if (!labels.length) return;

    Plotly.newPlot('adequacyRadarChart', [{
      type: 'scatterpolar', r: values, theta: labels, fill: 'toself',
      fillcolor: 'rgba(22,163,74,0.18)', line: { color: '#16a34a' },
      hovertemplate: '%{theta}: %{r}%<extra></extra>',
    }], {
      polar: {
        radialaxis: { visible: true, range: [0, 100], gridcolor: grid },
        angularaxis: { gridcolor: grid }, bgcolor: 'transparent',
      },
      paper_bgcolor: 'transparent',
      font: { color: fontColor, family: 'Inter, sans-serif', size: 10 },
      margin: { t: 40, b: 20, l: 50, r: 50 },
    }, PLOTLY_CONFIG);
  }

  function drawTabs(targets, derivations) {
    const tabBar = document.getElementById('microTabBar');
    const tabContents = document.getElementById('microTabContents');
    tabBar.innerHTML = '';
    tabContents.innerHTML = '';

    GROUPS.forEach((group, idx) => {
      const btn = document.createElement('button');
      btn.className = `tab-btn${idx === 0 ? ' active' : ''}`;
      btn.textContent = `${group.icon} ${t(group.labelKey)}`;
      btn.addEventListener('click', () => {
        tabBar.querySelectorAll('.tab-btn').forEach((b) => b.classList.remove('active'));
        tabContents.querySelectorAll('.tab-content').forEach((c) => c.classList.remove('active'));
        btn.classList.add('active');
        document.getElementById(`tab-${group.key}`).classList.add('active');
      });
      tabBar.appendChild(btn);

      const content = document.createElement('div');
      content.className = `tab-content${idx === 0 ? ' active' : ''}`;
      content.id = `tab-${group.key}`;

      const grid = document.createElement('div');
      grid.className = 'micro-grid';

      group.keys.forEach((key) => {
        const value = targets[key];
        if (value === undefined || value === null) return;
        const d = derivations[key] || {};
        const badge = METHOD_BADGE[d.method] || METHOD_BADGE.population_fixed;
        const isLimit = key === 'sodium_mg';
        // The engine shouts its safety-critical modifiers -- CAPPED AT...,
        // FLUID RESTRICTED..., IRON OVERLOAD RISK... -- and those belong on
        // the face of the card, not folded away behind "show details" with
        // the ordinary adjustments.
        const alerts = (d.modifiers || []).filter((m) => /^[A-Z][A-Z ]{4,}/.test(m));

        const card = document.createElement('div');
        card.className = `micro-card${isLimit ? ' is-limit' : ''}${alerts.length ? ' is-alert' : ''}`;
        card.innerHTML = `
          <div class="micro-head">
            <span class="label">${escapeHtml(d.label || LABELS[key] || key)}</span>
            <span class="method-badge ${badge.cls}" title="${escapeHtml(t(`method.${d.method}`, d.method || ''))}">
              ${badge.icon}
            </span>
          </div>
          <div class="value">${escapeHtml(fmt(value, d.unit || ''))}</div>
          <div class="hint">${isLimit ? escapeHtml(t('common.upperLimit')) : escapeHtml(t(`method.${d.method}`, ''))}</div>
          ${alerts.length ? `
            <div class="micro-alert">
              <strong>${escapeHtml(t('common.safetyNote'))}</strong>
              ${alerts.map((m) => `<p>${escapeHtml(m)}</p>`).join('')}
            </div>` : ''}
          ${d.formula ? `<button type="button" class="micro-why">${escapeHtml(t('common.showDetails'))}</button>` : ''}
          <div class="micro-detail" hidden>
            ${d.formula ? `<div class="detail-row"><span>${escapeHtml(t('nutrients.formula'))}</span><code>${escapeHtml(d.formula)}</code></div>` : ''}
            ${d.rationale ? `<p class="detail-rationale">${escapeHtml(d.rationale)}</p>` : ''}
            ${(d.upper_limit && d.upper_limit_basis === 'total') ? `
              <div class="detail-row">
                <span>${escapeHtml(t('common.upperLimit'))}</span>
                <code>${escapeHtml(fmt(d.upper_limit, d.unit || ''))} ${escapeHtml(d.upper_limit_citation || '')}</code>
              </div>` : ''}
            ${d.capped_at_upper_limit ? `
              <div class="detail-row">
                <span>${escapeHtml(t('common.cappedAtUL'))}</span>
                <code>${escapeHtml(fmt(d.uncapped_value, d.unit || ''))} &rarr; ${escapeHtml(fmt(d.value, d.unit || ''))}</code>
              </div>` : ''}
            ${(d.modifiers && d.modifiers.length) ? `
              <div class="detail-mods">
                <strong>${escapeHtml(t('nutrients.appliedAdjustments'))}</strong>
                <ul>${d.modifiers.map((m) => `<li>${escapeHtml(m)}</li>`).join('')}</ul>
              </div>` : ''}
            ${d.citation ? `<div class="detail-cite">${escapeHtml(t('nutrients.source'))}: ${escapeHtml(d.citation)}</div>` : ''}
          </div>
        `;
        const why = card.querySelector('.micro-why');
        if (why) {
          why.addEventListener('click', () => {
            const detail = card.querySelector('.micro-detail');
            const open = !detail.hidden;
            detail.hidden = open;
            why.textContent = open ? t('common.showDetails') : t('common.hideDetails');
            card.classList.toggle('is-open', !open);
          });
        }
        grid.appendChild(card);
      });

      content.appendChild(grid);
      tabContents.appendChild(content);
    });
  }

  function drawCarbQuality(cq) {
    const host = document.getElementById('carbQualityCard');
    host.innerHTML = '';
    if (!cq || !cq.applies) return;
    const card = document.createElement('div');
    card.className = 'section-card';
    card.innerHTML = `
      <h3>🌾 ${escapeHtml(t('nutrients.carbQuality'))}
        ${cq.priority === 'high' ? '<span class="badge badge-warning">Priority for you</span>' : ''}</h3>
      <p>${escapeHtml(cq.guidance || '')}</p>
      <ul class="tick-list">
        ${(cq.practical_steps || []).map((s) => `<li>${escapeHtml(s)}</li>`).join('')}
      </ul>
      ${cq.note ? `<p class="field-help">${escapeHtml(cq.note)}</p>` : ''}
    `;
    host.appendChild(card);
  }

  function drawAlerts(resp) {
    const host = document.getElementById('alertExpandables');
    host.innerHTML = '';
    const sections = [
      { key: 'deficiency_risks', title: `⚠️ ${t('nutrients.deficiencyRisks')}`, cls: 'alert-warning' },
      { key: 'disease_notes', title: `🩺 ${t('nutrients.diseaseNotes')}`, cls: 'alert-info' },
      { key: 'medication_interactions', title: `💊 ${t('nutrients.medNotes')}`, cls: 'alert-danger' },
      { key: 'lifestyle_notes', title: `🚭 ${t('nutrients.lifestyleNotes')}`, cls: 'alert-info' },
      { key: 'clinical_commentary', title: `📝 ${t('nutrients.commentary')}`, cls: 'alert-info' },
      { key: 'icmr_references', title: `📚 ${t('nutrients.references')}`, cls: 'alert-info' },
    ];
    sections.forEach((s) => {
      const items = resp[s.key] || [];
      if (!items.length) return;
      const box = document.createElement('div');
      box.className = 'expandable';
      box.innerHTML = `
        <div class="expandable-header">
          <span>${escapeHtml(s.title)} (${items.length})</span><span aria-hidden="true">▼</span>
        </div>
        <div class="expandable-body">
          ${items.map((i) => `<div class="alert ${s.cls}">${escapeHtml(i)}</div>`).join('')}
        </div>`;
      box.querySelector('.expandable-header')
        .addEventListener('click', () => box.classList.toggle('open'));
      host.appendChild(box);
    });
  }

  function drawRemoved(removed) {
    const host = document.getElementById('removedCard');
    host.innerHTML = '';
    if (!removed || !Object.keys(removed).length) return;
    const box = document.createElement('div');
    box.className = 'expandable';
    box.innerHTML = `
      <div class="expandable-header">
        <span>🚫 ${escapeHtml(t('nutrients.removedTitle'))} (${Object.keys(removed).length})</span>
        <span aria-hidden="true">▼</span>
      </div>
      <div class="expandable-body">
        <p class="field-help">${escapeHtml(t('nutrients.removedIntro'))}</p>
        ${Object.values(removed).map((r) => `
          <div class="removed-item">
            <strong>${escapeHtml(r.label)}</strong>
            <p>${escapeHtml(r.reason)}</p>
            <span class="detail-cite">${escapeHtml(r.citation)}</span>
          </div>`).join('')}
      </div>`;
    box.querySelector('.expandable-header')
      .addEventListener('click', () => box.classList.toggle('open'));
    host.appendChild(box);
  }
}

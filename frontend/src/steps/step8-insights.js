import { postJSON, escapeHtml } from '../api.js';
import { state } from '../state.js';
import { goToStep } from '../main.js';
import { t } from '../i18n.js';
import { showSkeleton, emptyState, errorState, chartTheme, PLOTLY_CONFIG } from '../ui.js';
import { renderTrendsCard } from '../trends-card.js';

export function renderInsights(root) {
  root.innerHTML = `
    <h2 class="step-header">📊 ${escapeHtml(t('insights.title'))}</h2>
    <p class="step-description">${escapeHtml(t('insights.description'))}</p>
    <div id="insights-trends"></div>
    <div id="insights-loading"></div>
    <div id="insights-content" style="display:none;"></div>
  `;
  renderTrendsCard(root.querySelector('#insights-trends'));

  if (!state.healthProfile) {
    root.querySelector('#insights-loading').innerHTML = emptyState({
      icon: '📝',
      title: t('insights.needProfile'),
      body: t('insights.needProfileBody'),
      actionLabel: t('insights.goToProfile'),
      actionId: 'insightsGoProfile',
    });
    root.querySelector('#insightsGoProfile')?.addEventListener('click', () => goToStep(1));
    return;
  }

  loadInsights();

  async function loadInsights() {
    const loadingEl = root.querySelector('#insights-loading');
    const contentEl = root.querySelector('#insights-content');
    loadingEl.style.display = 'block';
    contentEl.style.display = 'none';
    showSkeleton(loadingEl, 'metrics', 2);

    try {
      const payload = {
        user_id: state.userId,
        health_profile: state.healthProfile || {},
        preference_profile: state.preferenceProfile || {},
        daily_targets: state.nutrientResponse?.daily_targets || {}
      };
      const data = await postJSON('/analytics', payload);
      state.analyticsResponse = data;

      loadingEl.style.display = 'none';
      contentEl.style.display = 'block';

      const healthScore = data.health_score ?? data.summary?.health_score ?? '—';
      const adherenceRisk = data.adherence_risk ?? data.summary?.adherence_risk ?? 'unknown';
      const riskBadge = adherenceRisk === 'low' ? 'badge-success'
        : adherenceRisk === 'medium' ? 'badge-warning'
        : adherenceRisk === 'high' ? 'badge-danger' : 'badge-info';

      const insights = data.insights || data.recommendations || [];
      // The adequacy payload is {overall_score, nutrients:{key:{score,...}}}.
      // The previous code iterated the wrapper object and compared its values
      // as numbers, so the chart plotted "overall_score" and "nutrients" as
      // category names with a score of 0. Read `.nutrients` and pull `.score`.
      const adequacyPayload = data.nutrient_adequacy || data.nutrient_compliance || {};
      const nutrientAdequacy = adequacyPayload.nutrients || adequacyPayload;

      // Show the WORST scores first — a compliance chart is for spotting gaps,
      // not for admiring the nutrients that are already fine.
      const nutrientEntries = Object.entries(nutrientAdequacy)
        .map(([key, v]) => [
          (v && typeof v === 'object' ? (v.label || key) : key),
          (v && typeof v === 'object' ? Number(v.score) : Number(v)),
          (v && typeof v === 'object' ? v.status : null),
        ])
        .filter((e) => Number.isFinite(e[1]))
        .sort((a, b) => a[1] - b[1])
        .slice(0, 10);

      let insightsHtml = '';
      if (Array.isArray(insights) && insights.length > 0) {
        insightsHtml = insights.map(i => {
          const text = typeof i === 'string' ? i : (i.message || i.text || JSON.stringify(i));
          return `<div class="alert alert-info">${escapeHtml(text)}</div>`;
        }).join('');
      } else {
        insightsHtml = emptyState({
          icon: '🌱',
          title: t('insights.noneYet'),
          body: t('insights.noneYetBody'),
          actionLabel: t('insights.logAdherence'),
          actionId: 'insightsGoAdherence',
        });
      }

      contentEl.innerHTML = `
        <div class="metrics-row">
          <div class="metric-card">
            <div class="metric-value primary">${healthScore}<span style="font-size:0.5em;opacity:0.7">/100</span></div>
            <div class="metric-label">${escapeHtml(t('insights.healthScore'))}</div>
          </div>
          <div class="metric-card">
            <div class="metric-value"><span class="badge ${riskBadge}">${escapeHtml(String(adherenceRisk))}</span></div>
            <div class="metric-label">${escapeHtml(t('insights.adherenceRisk'))}</div>
          </div>
        </div>

        <div class="section-card">
          <h3>💡 ${escapeHtml(t('insights.personalised'))}</h3>
          ${insightsHtml}
        </div>

        <div class="section-card">
          <h3>📊 Nutrient Adequacy</h3>
          <div class="chart-container" id="insights-nutrient-chart"></div>
        </div>
      `;

      root.querySelector('#insightsGoAdherence')?.addEventListener('click', () => goToStep(7));

      // Plotly nutrient compliance chart
      if (nutrientEntries.length > 0 && typeof Plotly !== 'undefined') {
        const theme = chartTheme();
        const fontColor = theme.font.color;
        const gridColor = theme.xaxis.gridcolor;

        const names = nutrientEntries.map((e) => String(e[0]).replace(/_/g, ' '));
        const scores = nutrientEntries.map((e) => e[1]);
        // Colour by how short the nutrient is, so the gaps are obvious at a glance.
        const colors = scores.map((s2) =>
          s2 >= 90 ? '#16a34a' : s2 >= 75 ? '#d97706' : '#dc2626');

        Plotly.newPlot(root.querySelector('#insights-nutrient-chart'), [{
          x: names,
          y: scores,
          type: 'bar',
          marker: { color: colors, line: { width: 0 } },
          hovertemplate: '%{x}<br>Adequacy: %{y}%<extra></extra>'
        }], {
          title: { text: 'Nutrients needing the most attention', font: { color: fontColor, size: 14 } },
          xaxis: { color: fontColor, gridcolor: gridColor, tickangle: -30 },
          yaxis: { title: 'Adequacy %', range: [0, 100], color: fontColor, gridcolor: gridColor },
          plot_bgcolor: 'transparent',
          paper_bgcolor: 'transparent',
          font: { color: fontColor, family: 'Inter, sans-serif' },
          margin: { t: 45, r: 20, b: 90, l: 55 }
        }, PLOTLY_CONFIG);
      }
    } catch (err) {
      contentEl.style.display = 'none';
      loadingEl.style.display = 'block';
      errorState(loadingEl, err, loadInsights);
    }
  }
}

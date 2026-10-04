// src/trends-card.js
//
// "Your trends": weight, waist and lab values over time, from
// /api/observations/series. There was no history before: the profile kept one
// weight, so neither the person nor their dietitian could see a change.
import { getJSON, escapeHtml } from './api.js';
import { state } from './state.js';
import { chartTheme, PLOTLY_CONFIG, formatDate } from './ui.js';

const KEYS = ['weight', 'waist', 'hba1c', 'fbs', 'egfr', 'hemoglobin', 'ldl', 'triglycerides'];

// Asian Indian waist cut-offs (Misra et al., consensus 2009; ICMR-INDIAB):
// the only reference drawn, because it does not depend on a diagnosis.
function waistCutoff() {
  const g = state.healthProfile?.gender;
  return g === 'male' ? 90 : g === 'female' ? 80 : null;
}

export async function renderTrendsCard(host) {
  host.innerHTML = `
    <div class="section-card">
      <h3>📉 Your trends</h3>
      <div id="trendsBody"><p class="text-muted">Loading…</p></div>
    </div>`;
  const body = host.querySelector('#trendsBody');
  const params = KEYS.map((k) => `keys=${encodeURIComponent(k)}`).join('&');
  const data = await getJSON(`/api/observations/series?${params}`, { silent: true });
  if (!data) { body.innerHTML = '<p class="text-muted">Trends could not be loaded.</p>'; return; }

  // A line needs two points; a single value is shown as the latest reading.
  const charted = KEYS.filter((k) => (data.series[k] || []).length >= 2);
  const single = KEYS.filter((k) => (data.series[k] || []).length === 1);
  if (!charted.length && !single.length) {
    body.innerHTML = `<p class="text-muted">Nothing recorded yet. Your weight is added each time you save your
      profile, and lab results when you save them from an uploaded report.</p>`;
    return;
  }

  body.innerHTML = `
    ${single.length ? `<p style="font-size:0.9rem;">${single.map((k) => {
      const p = data.series[k][0];
      return `<strong>${escapeHtml(data.names[k])}</strong>: ${escapeHtml(String(p.value))} ${escapeHtml(data.units[k])}
        <span class="text-muted">(${escapeHtml(formatDate(p.date))})</span>`;
    }).join(' · ')}</p>` : ''}
    <div class="trend-grid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;">
      ${charted.map((k) => `<div class="chart-container" id="trend-${k}" style="min-height:220px;"></div>`).join('')}
    </div>`;

  if (typeof Plotly === 'undefined') return;  // main.js redraws on 'plotly-ready'
  const theme = chartTheme();
  for (const key of charted) {
    const points = data.series[key];
    const shapes = [];
    const cutoff = key === 'waist' ? waistCutoff() : null;
    if (cutoff) {
      shapes.push({ type: 'line', xref: 'paper', x0: 0, x1: 1, y0: cutoff, y1: cutoff,
        line: { dash: 'dot', width: 1, color: '#dc2626' } });
    }
    Plotly.newPlot(host.querySelector(`#trend-${key}`), [{
      x: points.map((p) => p.date),
      y: points.map((p) => p.value),
      type: 'scatter',
      mode: 'lines+markers',
      line: { width: 2 },
      hovertemplate: `%{x}<br>%{y} ${data.units[key]}<extra></extra>`,
    }], {
      ...theme,
      title: { text: `${data.names[key]} (${data.units[key]})`, font: { size: 13, color: theme.font.color } },
      xaxis: { ...theme.xaxis, type: 'date' },
      margin: { t: 40, r: 12, b: 40, l: 48 },
      shapes,
      annotations: cutoff ? [{ xref: 'paper', x: 1, y: cutoff, xanchor: 'right', yanchor: 'bottom',
        text: `Asian Indian cut-off ${cutoff} cm`, showarrow: false, font: { size: 10, color: '#dc2626' } }] : [],
    }, PLOTLY_CONFIG);
  }
}

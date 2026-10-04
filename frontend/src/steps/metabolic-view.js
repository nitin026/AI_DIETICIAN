/**
 * src/steps/metabolic-view.js
 * Precision Metabolic Intelligence Lab:
 * 1. Interactive 180-Minute Postprandial Glucose Curve Simulator & Meal Sequencing
 * 2. Gut Microbiome 30-Plant Biodiversity Tracker
 * 3. South Asian Cardiometabolic Risk Stratification
 */

import { getJSON, postJSON, escapeHtml, toast } from '../api.js';
import { state } from '../state.js';
import { chartTheme, PLOTLY_CONFIG } from '../ui.js';

export function renderMetabolicLab(root) {
  const wrapper = document.createElement('div');
  wrapper.className = 'metabolic-lab-wrapper';
  wrapper.style.cssText = 'max-width:1080px;margin:0 auto;padding:1rem;';

  wrapper.innerHTML = `
    <!-- Header Banner -->
    <div class="section-card" style="padding:1.75rem;margin-bottom:1.5rem;background:linear-gradient(135deg, var(--bg-card) 0%, var(--bg-subtle) 100%);border-left:5px solid var(--primary);">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:1rem;">
        <div>
          <span style="font-size:0.85rem;color:var(--text-muted);font-weight:700;text-transform:uppercase;letter-spacing:0.5px;">Scientific Metabolic Modeling</span>
          <h1 style="margin:0.25rem 0 0.5rem 0;font-size:1.8rem;display:flex;align-items:center;gap:0.5rem;">
            <span>🔬 Metabolic Lab</span>
            <span class="badge badge-success" style="font-size:0.75rem;">Precision Medicine</span>
          </h1>
          <p style="margin:0;color:var(--text-secondary);font-size:0.95rem;max-width:760px;">
            Simulate your postprandial glucose response, optimize meal sequencing, monitor your 30-plant weekly microbiome biodiversity, and evaluate South Asian cardiometabolic risk.
          </p>
        </div>
        <div>
          <button type="button" id="metaExportBtn" class="btn btn-secondary btn-sm">
            📥 Export Clinical Report
          </button>
        </div>
      </div>
    </div>

    <!-- TAB NAVIGATION: Glucose Simulator / Gut Diversity / Risk Assessment -->
    <div class="tab-bar" id="metaTabBar" style="margin-bottom:1.5rem;">
      <button class="tab-btn active" data-meta-tab="glucose">📈 Glucose Excursion & Sequencing</button>
      <button class="tab-btn" data-meta-tab="gut">🌱 Gut Microbiome (30 Plants/Wk)</button>
      <button class="tab-btn" data-meta-tab="risk">🫀 Cardiometabolic Risk Index</button>
    </div>

    <!-- TAB 1: GLUCOSE CURVE SIMULATOR -->
    <div id="tabContentGlucose" class="meta-tab-panel">
      <div class="form-row form-row-2" style="margin-bottom:1.5rem;">
        <!-- Left: Interactive Sliders -->
        <div class="section-card" style="padding:1.5rem;">
          <h3 style="font-size:1.1rem;margin:0 0 1rem 0;">🍽️ Meal Composition</h3>

          <div class="form-group" style="margin-bottom:1rem;">
            <div style="display:flex;justify-content:space-between;margin-bottom:0.25rem;">
              <label for="sliderCarbs" style="font-weight:600;">Carbohydrates (g)</label>
              <strong id="valCarbs">55 g</strong>
            </div>
            <input type="range" id="sliderCarbs" min="10" max="150" value="55" step="1" style="width:100%;" />
          </div>

          <div class="form-group" style="margin-bottom:1rem;">
            <div style="display:flex;justify-content:space-between;margin-bottom:0.25rem;">
              <label for="sliderFiber" style="font-weight:600;">Dietary Fiber (g)</label>
              <strong id="valFiber">8 g</strong>
            </div>
            <input type="range" id="sliderFiber" min="0" max="30" value="8" step="1" style="width:100%;" />
          </div>

          <div class="form-group" style="margin-bottom:1rem;">
            <div style="display:flex;justify-content:space-between;margin-bottom:0.25rem;">
              <label for="sliderProtein" style="font-weight:600;">Protein (g)</label>
              <strong id="valProtein">22 g</strong>
            </div>
            <input type="range" id="sliderProtein" min="5" max="70" value="22" step="1" style="width:100%;" />
          </div>

          <div class="form-group" style="margin-bottom:1.25rem;">
            <div style="display:flex;justify-content:space-between;margin-bottom:0.25rem;">
              <label for="sliderFat" style="font-weight:600;">Healthy Fats (g)</label>
              <strong id="valFat">12 g</strong>
            </div>
            <input type="range" id="sliderFat" min="0" max="40" value="12" step="1" style="width:100%;" />
          </div>

          <div class="check-row" style="margin-bottom:1.25rem;">
            <label class="check-pill">
              <input type="checkbox" id="chkPrediabetes" ${state.healthProfile?.diseases?.some((d) => String(d).toLowerCase().includes('prediabetes')) ? 'checked' : ''} />
              <span>Prediabetes</span>
            </label>
            <label class="check-pill">
              <input type="checkbox" id="chkDiabetes" ${state.healthProfile?.diseases?.some((d) => String(d).toLowerCase().includes('diabetes') && !String(d).toLowerCase().includes('pre')) ? 'checked' : ''} />
              <span>Type-2 Diabetes</span>
            </label>
          </div>

          <button type="button" id="btnRecalcGlucose" class="btn btn-primary btn-block">
            ⚡ Simulate Curve
          </button>
        </div>

        <!-- Right: Real-time Stat Callouts -->
        <div class="section-card" style="padding:1.5rem;">
          <h3 style="font-size:1.1rem;margin:0 0 1rem 0;">⚡ Predicted Glycemic Impact</h3>
          <div class="glucose-metric-grid">
            <div class="glucose-stat-box">
              <div class="glucose-stat-val" id="dispStdPeak">—</div>
              <div class="glucose-stat-label">Standard Peak</div>
            </div>
            <div class="glucose-stat-box">
              <div class="glucose-stat-val" id="dispSeqPeak" style="color:var(--success);">—</div>
              <div class="glucose-stat-label">Sequenced Peak</div>
            </div>
            <div class="glucose-stat-box">
              <div class="glucose-stat-val" id="dispBluntPct" style="color:var(--primary);">—</div>
              <div class="glucose-stat-label">Spike Blunted</div>
            </div>
            <div class="glucose-stat-box">
              <div class="glucose-stat-val" id="dispStability">—</div>
              <div class="glucose-stat-label">Stability Index</div>
            </div>
          </div>

          <div style="padding:0.85rem;background:var(--bg-subtle);border-radius:var(--radius-sm);border:1px solid var(--border-subtle);font-size:0.82rem;line-height:1.45;color:var(--text-secondary);">
            <strong>Evidence Basis:</strong> Eating vegetables/fiber first slows gastric emptying via GLP-1 secretion. Eating protein next slows carbohydrate absorption further. In Shukla et al. (<em>Diabetes Care</em> 2015; 11 adults with type 2 diabetes) post-meal glucose peaks were about 30–40% lower when carbohydrate came last; individual responses vary.
          </div>
        </div>
      </div>

      <!-- 180-Minute Plotly Glucose Chart -->
      <div class="section-card" style="padding:1.5rem;margin-bottom:1.5rem;">
        <h3 style="font-size:1.1rem;margin:0 0 0.25rem 0;">📊 Illustrative glucose curve (simulation)</h3>
        <p style="font-size:0.8rem;color:var(--text-muted);margin:0 0 1rem;">
          A model of how eating order can change a typical post-meal curve. It is not your glucose data,
          and no device is connected.</p>
        <div id="glucosePlotContainer" style="height:360px;width:100%;"></div>
      </div>

      <!-- Step-by-Step Sequencing Protocol -->
      <div class="section-card" style="padding:1.5rem;">
        <h3 style="font-size:1.1rem;margin:0 0 1rem 0;">🥗 Clinical Food Sequencing Protocol for this Meal</h3>
        <div id="sequencingStepsContainer"></div>
      </div>
    </div>

    <!-- TAB 2: GUT MICROBIOME 30-PLANT DIVERSITY -->
    <div id="tabContentGut" class="meta-tab-panel" style="display:none;">
      <div class="section-card" style="padding:1.5rem;margin-bottom:1.5rem;">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:1rem;margin-bottom:1rem;">
          <div>
            <h3 style="margin:0 0 0.25rem 0;font-size:1.2rem;">🌱 Weekly Plant Species Biodiversity</h3>
            <p style="margin:0;color:var(--text-muted);font-size:0.875rem;">
              The American Gut Project benchmark demonstrates that eating ≥ 30 distinct plant foods weekly optimizes short-chain fatty acid (SCFA) production and microbiome resilience.
            </p>
          </div>
          <div id="gutBadgeSlot"></div>
        </div>

        <div style="display:flex;align-items:baseline;gap:0.75rem;margin-bottom:0.75rem;">
          <span style="font-size:2.4rem;font-weight:800;color:var(--primary);" id="gutPlantCount">0</span>
          <span style="font-size:1.2rem;color:var(--text-muted);">/ 30 Plants Target</span>
        </div>

        <div style="width:100%;height:10px;background:var(--border-subtle);border-radius:var(--radius-pill);overflow:hidden;margin-bottom:1.5rem;">
          <div id="gutProgressBar" style="width:0%;height:100%;background:var(--primary);border-radius:var(--radius-pill);transition:width 0.4s;"></div>
        </div>

        <div id="gutCategoriesContainer"></div>
      </div>
    </div>

    <!-- TAB 3: CARDIOMETABOLIC RISK INDEX -->
    <div id="tabContentRisk" class="meta-tab-panel" style="display:none;">
      <div class="section-card" style="padding:1.5rem;margin-bottom:1.5rem;">
        <h3 style="font-size:1.2rem;margin:0 0 0.5rem 0;">🫀 South Asian Cardiometabolic Risk Stratification</h3>
        <p style="color:var(--text-muted);font-size:0.875rem;margin-bottom:1.25rem;">
          Calibrated specifically for South Asian populations using Asian-Indian BMI cutoffs (healthy ≤ 22.9), visceral adiposity proxies, and objective blood biomarkers.
        </p>

        <div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(280px, 1fr));gap:1.25rem;margin-bottom:1.5rem;">
          <div style="padding:1.5rem;background:var(--bg-subtle);border-radius:var(--radius-md);border:1px solid var(--border-subtle);text-align:center;">
            <div style="font-size:0.85rem;color:var(--text-muted);font-weight:600;text-transform:uppercase;">Metabolic Health Score</div>
            <div id="riskScoreVal" style="font-size:3.2rem;font-weight:800;line-height:1.2;margin:0.5rem 0;color:var(--primary);">—</div>
            <div id="riskTierBadge" class="badge badge-success" style="font-size:0.85rem;">—</div>
            <p id="riskSummaryText" style="font-size:0.85rem;color:var(--text-secondary);margin-top:0.75rem;line-height:1.4;"></p>
          </div>

          <div style="padding:1.5rem;background:var(--bg-subtle);border-radius:var(--radius-md);border:1px solid var(--border-subtle);">
            <h4 style="margin:0 0 0.75rem 0;font-size:0.95rem;">Identified Risk Factors</h4>
            <div id="riskFactorsList" style="display:flex;flex-direction:column;gap:0.5rem;"></div>
          </div>
        </div>

        <div class="section-card" style="padding:1.25rem;background:var(--bg-card);border:1px solid var(--border-subtle);">
          <h4 style="margin:0 0 0.5rem 0;font-size:0.95rem;">🎯 Key Evidence-Based Clinical Recommendations</h4>
          <ul id="riskRecsList" style="padding-left:1.25rem;margin:0;font-size:0.85rem;color:var(--text-secondary);line-height:1.6;"></ul>
        </div>
      </div>
    </div>
  `;

  root.appendChild(wrapper);

  // Attach tab buttons
  const tabBtns = wrapper.querySelectorAll('.tab-btn');
  tabBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      tabBtns.forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      const tab = btn.dataset.metaTab;
      wrapper.querySelector('#tabContentGlucose').style.display = tab === 'glucose' ? 'block' : 'none';
      wrapper.querySelector('#tabContentGut').style.display = tab === 'gut' ? 'block' : 'none';
      wrapper.querySelector('#tabContentRisk').style.display = tab === 'risk' ? 'block' : 'none';

      if (tab === 'gut') loadGutDiversity();
      if (tab === 'risk') loadRiskAssessment();
    });
  });

  // Attach sliders listeners
  const sCarbs = wrapper.querySelector('#sliderCarbs');
  const sFiber = wrapper.querySelector('#sliderFiber');
  const sProt = wrapper.querySelector('#sliderProtein');
  const sFat = wrapper.querySelector('#sliderFat');

  sCarbs.addEventListener('input', () => { wrapper.querySelector('#valCarbs').textContent = `${sCarbs.value} g`; });
  sFiber.addEventListener('input', () => { wrapper.querySelector('#valFiber').textContent = `${sFiber.value} g`; });
  sProt.addEventListener('input', () => { wrapper.querySelector('#valProtein').textContent = `${sProt.value} g`; });
  sFat.addEventListener('input', () => { wrapper.querySelector('#valFat').textContent = `${sFat.value} g`; });

  wrapper.querySelector('#btnRecalcGlucose').addEventListener('click', runGlucoseSimulation);

  // Initial simulation
  runGlucoseSimulation();

  async function runGlucoseSimulation() {
    try {
      const carbs = Number(sCarbs.value);
      const fiber = Number(sFiber.value);
      const protein = Number(sProt.value);
      const fat = Number(sFat.value);
      const hasPrediabetes = wrapper.querySelector('#chkPrediabetes').checked;
      const hasDiabetes = wrapper.querySelector('#chkDiabetes').checked;

      const resp = await postJSON('/api/metabolic/simulate-glucose', {
        carbs_g: carbs,
        fiber_g: fiber,
        protein_g: protein,
        fat_g: fat,
        has_prediabetes: hasPrediabetes,
        has_diabetes: hasDiabetes,
      });

      wrapper.querySelector('#dispStdPeak').textContent = `${resp.standard_peak_mg_dl} mg/dL`;
      wrapper.querySelector('#dispSeqPeak').textContent = `${resp.sequenced_peak_mg_dl} mg/dL`;
      wrapper.querySelector('#dispBluntPct').textContent = `-${resp.peak_reduction_pct}%`;
      wrapper.querySelector('#dispStability').textContent = `${resp.stability_score}/100`;

      // Render Plotly curve
      renderPlotlyGlucose(resp);

      // Render sequencing steps
      const stepBox = wrapper.querySelector('#sequencingStepsContainer');
      stepBox.innerHTML = (resp.sequencing_protocol || []).map((s) => `
        <div class="sequencing-step-card">
          <div class="sequencing-num">${s.step}</div>
          <div style="flex:1;">
            <div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:0.25rem;">
              <strong>${escapeHtml(s.order)}</strong>
              <span class="badge badge-muted" style="font-size:0.75rem;">${escapeHtml(s.timing)}</span>
            </div>
            <p style="margin:0 0 0.35rem 0;font-size:0.82rem;color:var(--text-secondary);">${escapeHtml(s.mechanism)}</p>
            <div style="font-size:0.8rem;color:var(--primary);font-weight:500;">👉 ${escapeHtml(s.example)}</div>
          </div>
        </div>
      `).join('');

    } catch (err) {
      console.error('Failed to simulate glucose:', err);
    }
  }

  function renderPlotlyGlucose(data) {
    const std = data.curves.standard;
    const seq = data.curves.sequenced;

    const traceStd = {
      x: std.map((p) => p.time_min),
      y: std.map((p) => p.glucose_mg_dl),
      mode: 'lines',
      name: 'Standard Meal (No Sequencing)',
      line: { color: '#ef4444', width: 3, shape: 'spline' },
    };

    const traceSeq = {
      x: seq.map((p) => p.time_min),
      y: seq.map((p) => p.glucose_mg_dl),
      mode: 'lines',
      name: 'Sequenced Meal (Fiber 1st → Protein → Carbs)',
      line: { color: '#15803d', width: 3.5, shape: 'spline' },
    };

    const traceBaseline = {
      x: [0, 180],
      y: [data.fasting_baseline_mg_dl, data.fasting_baseline_mg_dl],
      mode: 'lines',
      name: 'Fasting Baseline',
      line: { color: '#94a3b8', width: 1.5, dash: 'dot' },
    };

    const theme = chartTheme();
    const layout = {
      ...theme,
      margin: { t: 20, r: 25, l: 45, b: 40 },
      xaxis: { title: 'Time (Minutes Post-Meal)', dtick: 30 },
      yaxis: { title: 'Blood Glucose (mg/dL)' },
      legend: { orientation: 'h', y: -0.25, x: 0 },
      hovermode: 'x unified',
    };

    if (window.Plotly) {
      window.Plotly.newPlot('glucosePlotContainer', [traceStd, traceSeq, traceBaseline], layout, PLOTLY_CONFIG);
    }
  }

  async function loadGutDiversity() {
    try {
      const resp = await getJSON(`/api/metabolic/gut-diversity/${encodeURIComponent(state.userId)}`);
      if (!resp || resp.status === 'not_assessed') {
        wrapper.querySelector('#gutPlantCount').textContent = '—';
        wrapper.querySelector('#gutBadgeSlot').innerHTML =
          `<span class="badge badge-muted">${escapeHtml(resp?.message || 'Not yet measured')}</span>`;
        return;
      }
      wrapper.querySelector('#gutPlantCount').textContent = resp.unique_plants_count;
      wrapper.querySelector('#gutProgressBar').style.width = `${resp.diversity_percentage}%`;
      // Only known class names reach the class attribute.
      const badge = ['badge-success', 'badge-warning', 'badge-danger', 'badge-info'].includes(resp.badge_class)
        ? resp.badge_class : 'badge-info';
      wrapper.querySelector('#gutBadgeSlot').innerHTML = `<span class="badge ${badge}">${escapeHtml(resp.status_label)}</span>`;

      const catBox = wrapper.querySelector('#gutCategoriesContainer');
      catBox.innerHTML = Object.entries(resp.category_breakdown || {}).map(([cat, plants]) => `
        <div class="plant-category-box">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.5rem;">
            <strong style="font-size:0.9rem;">${escapeHtml(cat)}</strong>
            <span class="badge badge-muted">${plants.length} species</span>
          </div>
          <div>
            ${plants.map((p) => `<span class="plant-pill">🌿 ${escapeHtml(p)}</span>`).join('')}
          </div>
        </div>
      `).join('');
    } catch (err) {
      console.error('Failed to load gut diversity:', err);
    }
  }

  async function loadRiskAssessment() {
    try {
      if (!state.healthProfile?.height_cm || !state.healthProfile?.weight_kg) {
        throw new Error('Complete your profile (height and weight) to see your risk factors.');
      }
      const hcm = Number(state.healthProfile.height_cm);
      const wkg = Number(state.healthProfile.weight_kg);
      const bmi = wkg / ((hcm / 100) ** 2);

      const resp = await postJSON('/api/metabolic/risk-assessment', {
        bmi: bmi,
        age: Number(state.healthProfile?.age || 30),
        gender: state.healthProfile?.gender || 'male',
        activity_level: state.healthProfile?.activity_level || 'sedentary',
        diseases: state.healthProfile?.diseases || [],
      });

      wrapper.querySelector('#riskScoreVal').textContent = `${resp.metabolic_health_score}/100`;
      wrapper.querySelector('#riskScoreVal').style.color = resp.color;
      wrapper.querySelector('#riskTierBadge').textContent = resp.tier;
      wrapper.querySelector('#riskSummaryText').textContent = resp.summary;

      const fList = wrapper.querySelector('#riskFactorsList');
      fList.innerHTML = (resp.risk_factors_identified || []).map((f) => `
        <div style="display:flex;justify-content:space-between;align-items:center;font-size:0.85rem;padding:0.4rem 0;border-bottom:1px dashed var(--border-subtle);">
          <span>${escapeHtml(f.factor)}</span>
          <span class="badge badge-danger">-${f.deduction} pts</span>
        </div>
      `).join('') || '<div style="color:var(--text-muted);font-size:0.85rem;">No critical metabolic risk deductions identified.</div>';

      const rList = wrapper.querySelector('#riskRecsList');
      rList.innerHTML = (resp.key_lifestyle_targets || []).map((r) => `<li>${escapeHtml(r)}</li>`).join('');

    } catch (err) {
      console.error('Failed to load risk assessment:', err);
    }
  }

  // Export report button
  wrapper.querySelector('#metaExportBtn')?.addEventListener('click', () => {
    toast.success('Metabolic profile & glucose sequencing guide ready for download.', { title: 'Export Ready' });
    window.print();
  });
}

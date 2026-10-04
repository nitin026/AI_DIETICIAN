// src/steps/step1-profile.js
import { postFile, postJSON, putJSON, escapeHtml, toast } from '../api.js';
import { state } from '../state.js';
import { goToStep, renderWizardStepper } from '../main.js';
import { t } from '../i18n.js';
import { attachVoiceInput, renderVoiceLanguagePicker } from '../voice-input.js';
import { busyButton, errorState, todayIST } from '../ui.js';

const BIOMARKER_LABELS = {
  fbs: 'Fasting glucose (mg/dL)', hba1c: 'HbA1c (%)', hemoglobin: 'Haemoglobin (g/dL)',
  tsh: 'TSH (mIU/L)', cholesterol: 'Total cholesterol (mg/dL)', ldl: 'LDL (mg/dL)',
  hdl: 'HDL (mg/dL)', non_hdl: 'Non-HDL (mg/dL)', triglycerides: 'Triglycerides (mg/dL)',
  creatinine: 'Creatinine (mg/dL)', egfr: 'eGFR (mL/min/1.73m²)', potassium: 'Potassium (mmol/L)',
  alt: 'ALT / SGPT (U/L)', ast: 'AST / SGOT (U/L)', vitamin_d: 'Vitamin D (ng/mL)',
  vitamin_b12: 'Vitamin B12 (pg/mL)',
};

// Ordered by how common they are in Indian primary care, so the conditions
// most users need are the ones they see first.
const DISEASE_OPTIONS = [
  'Type-2 Diabetes', 'Prediabetes', 'Hypertension', 'High Cholesterol',
  'High Triglycerides', 'Hypothyroidism', 'Hyperthyroidism', 'Anaemia',
  'Vitamin D Deficiency', 'Vitamin B12 Deficiency', 'PCOS / PCOD',
  'Fatty Liver (NAFLD)', 'Obesity', 'Underweight', 'Chronic Kidney Disease',
  'Osteoporosis', 'Gout', 'Acidity / GERD', 'IBS', 'Kidney Stones',
];

const ADDICTION_OPTIONS = [
  ['never', 'profile.never'], ['monthly', 'profile.monthly'],
  ['weekly', 'profile.weekly'], ['daily', 'profile.daily'],
];

export function renderProfile(root) {
  renderWizardStepper(root, 1);

  const h = state.healthProfile || {};
  const wrapper = document.createElement('div');
  wrapper.innerHTML = `
    <h2 class="step-header">📋 ${escapeHtml(t('profile.title'))}</h2>
    <p class="step-description">${escapeHtml(t('profile.description'))}</p>

    <div id="voiceLangSlot" class="voice-lang-slot"></div>

    <div class="section-card">
      <h3>📄 ${escapeHtml(t('profile.labUpload'))} <span class="badge badge-muted">${escapeHtml(t('common.optional'))}</span></h3>
      <p class="field-help">${escapeHtml(t('profile.labUploadHelp'))}</p>
      <div class="form-group">
        <input type="file" id="labReportFile" accept=".pdf,.png,.jpg,.jpeg" />
      </div>
      <button class="btn btn-secondary" id="extractBiomarkersBtn">🔬 ${escapeHtml(t('profile.extract'))}</button>
      <div id="biomarkerResults"></div>
      <div id="inferredConditions"></div>
    </div>

    <div class="section-card">
      <h3>🧍 ${escapeHtml(t('profile.title'))}</h3>

      <div class="form-row form-row-2" style="margin-bottom:1rem;">
        <div class="form-group">
          <label for="profileName">Full Name</label>
          <input type="text" id="profileName" value="${escapeHtml(h.name || '')}"
                 placeholder="e.g. Rahul Sharma" />
        </div>
        <div class="form-group">
          <label for="profileGoal">Primary Nutrition Goal</label>
          <select id="profileGoal">
            <option value="lose_weight" ${(h.goal || 'lose_weight') === 'lose_weight' ? 'selected' : ''}>Lose Weight (Calorie Deficit)</option>
            <option value="maintain_weight" ${h.goal === 'maintain_weight' ? 'selected' : ''}>Maintain Weight (Balanced TDEE)</option>
            <option value="gain_muscle" ${h.goal === 'gain_muscle' ? 'selected' : ''}>Build Muscle (High Protein Surplus)</option>
            <option value="gain_weight" ${h.goal === 'gain_weight' ? 'selected' : ''}>Gain Weight (Calorie Surplus)</option>
          </select>
        </div>
      </div>

      <div class="form-row form-row-3">
        <div class="form-group">
          <label for="profileAge">${escapeHtml(t('profile.age'))}</label>
          <input type="number" id="profileAge" min="5" max="120" inputmode="numeric"
                 value="${h.age ?? 30}" />
        </div>
        <div class="form-group">
          <label for="profileGender">${escapeHtml(t('profile.gender'))}</label>
          <select id="profileGender">
            <option value="male" ${h.gender === 'male' ? 'selected' : ''}>${escapeHtml(t('profile.male'))}</option>
            <option value="female" ${h.gender === 'female' ? 'selected' : ''}>${escapeHtml(t('profile.female'))}</option>
            <option value="other" ${h.gender === 'other' ? 'selected' : ''}>${escapeHtml(t('profile.other'))}</option>
          </select>
        </div>
        <div class="form-group">
          <label for="profileOccupation">${escapeHtml(t('profile.occupation'))}</label>
          <input type="text" id="profileOccupation" value="${escapeHtml(h.occupation || 'Desk job')}"
                 placeholder="e.g. Teacher, Farmer, Software Engineer" />
        </div>
      </div>

      <div class="form-row form-row-3">
        <div class="form-group">
          <label for="profileHeight">${escapeHtml(t('profile.height'))}</label>
          <input type="number" id="profileHeight" min="50" max="250" step="0.5"
                 inputmode="decimal" value="${h.height_cm ?? 170}" />
          <span class="field-help" id="heightFeet"></span>
        </div>
        <div class="form-group">
          <label for="profileWeight">${escapeHtml(t('profile.weight'))}</label>
          <input type="number" id="profileWeight" min="10" max="300" step="0.5"
                 inputmode="decimal" value="${h.weight_kg ?? 70}" />
        </div>
        <div class="form-group">
          <label for="profileActivity">${escapeHtml(t('profile.activity'))}</label>
          <select id="profileActivity">
            <option value="sedentary" ${h.activity_level === 'sedentary' ? 'selected' : ''}>${escapeHtml(t('profile.activity.sedentary'))}</option>
            <option value="lightly_active" ${h.activity_level === 'lightly_active' ? 'selected' : ''}>${escapeHtml(t('profile.activity.light'))}</option>
            <option value="moderately_active" ${(h.activity_level || 'moderately_active') === 'moderately_active' ? 'selected' : ''}>${escapeHtml(t('profile.activity.moderate'))}</option>
            <option value="very_active" ${h.activity_level === 'very_active' ? 'selected' : ''}>${escapeHtml(t('profile.activity.very'))}</option>
            <option value="extra_active" ${h.activity_level === 'extra_active' ? 'selected' : ''}>${escapeHtml(t('profile.activity.extra'))}</option>
          </select>
        </div>
      </div>

      <div id="bmiDisplay" class="bmi-live"></div>

      <div class="form-group" id="lifeStageGroup" style="display:none;">
        <label>${escapeHtml(t('profile.lifeStage'))}</label>
        <div class="check-row">
          <label class="check-pill">
            <input type="checkbox" id="profilePregnant" ${h.pregnant ? 'checked' : ''} />
            <span>🤰 ${escapeHtml(t('profile.pregnant'))}</span>
          </label>
          <label class="check-pill">
            <input type="checkbox" id="profileLactating" ${h.lactating ? 'checked' : ''} />
            <span>🍼 ${escapeHtml(t('profile.lactating'))}</span>
          </label>
        </div>
        <span class="field-help">
          These change your iron, folate, iodine, calcium and vitamin A targets substantially.
        </span>
      </div>

      <div class="form-group">
        <label>${escapeHtml(t('profile.bmrEquation'))}</label>
        <div class="check-row">
          <label class="check-pill">
            <input type="radio" name="bmrEquation" value="icmr_nin_who_fao_unu"
                   ${(h.bmr_equation || 'icmr_nin_who_fao_unu') === 'icmr_nin_who_fao_unu' ? 'checked' : ''} />
            <span>🇮🇳 ICMR-NIN (recommended for Indians)</span>
          </label>
          <label class="check-pill">
            <input type="radio" name="bmrEquation" value="mifflin_st_jeor"
                   ${h.bmr_equation === 'mifflin_st_jeor' ? 'checked' : ''} />
            <span>Mifflin-St Jeor</span>
          </label>
        </div>
        <span class="field-help">
          ICMR-NIN applies a 10% downward correction because Indian body composition
          gives a lower basal metabolic rate than the international equations assume.
        </span>
      </div>
    </div>

    <div class="section-card">
      <h3>🩺 ${escapeHtml(t('profile.conditions'))}</h3>
      <div id="diseaseCheckboxes" class="condition-grid">
        ${DISEASE_OPTIONS.map((d) => {
          const checked = (h.diseases || state.inferredConditions || [])
            .some((x) => String(x).toLowerCase() === d.toLowerCase());
          return `<label class="check-pill">
            <input type="checkbox" value="${escapeHtml(d)}" ${checked ? 'checked' : ''} />
            <span>${escapeHtml(d)}</span>
          </label>`;
        }).join('')}
      </div>

      <div class="form-row form-row-2" style="margin-top:1rem;">
        <div class="form-group">
          <label for="otherDiseases">
            ${escapeHtml(t('profile.otherConditions'))}
            <span class="label-hint">${escapeHtml(t('common.speakOrType'))}</span>
          </label>
          <textarea id="otherDiseases" rows="2"
                    placeholder="e.g. Migraine, Asthma">${escapeHtml((h.otherDiseases || ''))}</textarea>
        </div>
        <div class="form-group">
          <label for="medications">
            ${escapeHtml(t('profile.medications'))}
            <span class="label-hint">${escapeHtml(t('common.speakOrType'))} · ${escapeHtml(t('common.commaSeparated'))}</span>
          </label>
          <textarea id="medications" rows="2"
                    placeholder="e.g. Metformin 500mg, Thyronorm 50mcg">${escapeHtml((h.medications || []).join(', '))}</textarea>
        </div>
      </div>
      <p class="field-help">
        Medicines matter here: metformin affects B12, warfarin affects vitamin K,
        and blood-pressure medicines affect potassium.
      </p>
    </div>

    <div class="section-card">
      <h3>🚭 ${escapeHtml(t('profile.lifestyle'))}</h3>
      <div class="form-row form-row-3">
        ${addictionSelect('profileSmoking', t('profile.smoking'), h.smoking)}
        ${addictionSelect('profileAlcohol', t('profile.alcohol'), h.alcohol)}
        ${addictionSelect('profileTobacco', t('profile.tobacco'), h.tobacco)}
      </div>
      <p class="field-help">
        Answering honestly changes your targets — smoking alone raises your
        vitamin C requirement by 35 mg a day.
      </p>

      <button class="btn btn-primary btn-block" id="saveProfileBtn">
        ${escapeHtml(t('common.saveContinue'))} →
      </button>
    </div>
  `;
  root.appendChild(wrapper);

  document.getElementById('voiceLangSlot').appendChild(renderVoiceLanguagePicker());
  attachVoiceInput(document.getElementById('otherDiseases'), { list: true });
  attachVoiceInput(document.getElementById('medications'), { list: true });
  attachVoiceInput(document.getElementById('profileOccupation'), { replace: true });

  /* ── Live BMI, height helper, life-stage visibility ──────────────── */

  const ageEl = document.getElementById('profileAge');
  const genderEl = document.getElementById('profileGender');
  const heightEl = document.getElementById('profileHeight');
  const weightEl = document.getElementById('profileWeight');

  function updateLive() {
    const hcm = Number(heightEl.value);
    const wkg = Number(weightEl.value);

    // Many Indian users know their height in feet and inches, not centimetres.
    if (hcm > 0) {
      const inches = hcm / 2.54;
      document.getElementById('heightFeet').textContent =
        `≈ ${Math.floor(inches / 12)}′ ${Math.round(inches % 12)}″`;
    }

    if (hcm > 0 && wkg > 0) {
      const bmi = wkg / ((hcm / 100) ** 2);
      // Asian-Indian BMI cut-offs, which are lower than the WHO international
      // ones because cardiometabolic risk rises at a lower BMI in South Asians.
      let cat, cls;
      if (bmi < 18.5) { cat = 'Underweight'; cls = 'badge-warning'; }
      else if (bmi < 23.0) { cat = 'Healthy'; cls = 'badge-success'; }
      else if (bmi < 25.0) { cat = 'Overweight'; cls = 'badge-warning'; }
      else { cat = 'Obese'; cls = 'badge-danger'; }

      document.getElementById('bmiDisplay').innerHTML = `
        <div class="metric-card compact">
          <div class="metric-value">${bmi.toFixed(1)}</div>
          <div class="metric-label">BMI <span class="badge ${cls}">${cat}</span></div>
        </div>
        <p class="field-help" style="font-size:0.82rem;line-height:1.45;color:var(--text-secondary);">
          <strong>Asian-Indian Cutoffs:</strong> Healthy 18.5–22.9, Overweight 23.0–24.9, Obese ≥25.0.<br>
          <span style="color:var(--text-muted);">Calibrated lower than WHO international benchmarks (healthy 18.5–24.9) because cardiometabolic risk increases at lower BMI levels in South Asian populations.</span>
        </p>`;
    }

    const female = genderEl.value === 'female';
    const age = Number(ageEl.value);
    document.getElementById('lifeStageGroup').style.display =
      (female && age >= 15 && age <= 50) ? 'block' : 'none';
  }

  [ageEl, genderEl, heightEl, weightEl].forEach((el) =>
    el.addEventListener('input', updateLive));
  genderEl.addEventListener('change', updateLive);
  updateLive();

  /* ── Lab report extraction ───────────────────────────────────────── */

  document.getElementById('extractBiomarkersBtn').addEventListener('click', async () => {
    const fileInput = document.getElementById('labReportFile');
    if (!fileInput.files.length) {
      toast.info('Choose a report file first.');
      return;
    }
    const btn = document.getElementById('extractBiomarkersBtn');
    const restore = busyButton(btn, t('profile.reading'));

    try {
      const resp = await postFile('/api/upload-report', fileInput.files[0]);
      if (!resp) return;
      state.reportResponse = resp;
      // Findings are not diagnoses, so nothing is ticked automatically.
      state.inferredConditions = [];
      state.labsForProfile = resp.labs_for_profile || null;

      // The backend returns {name: value} plus {name: status}. This read it as
      // an array, so `.length` was undefined and the table never rendered.
      const values = resp.biomarkers || {};
      const statuses = resp.statuses || {};
      const rows = Object.entries(values).filter(([, v]) => v !== null && v !== undefined);
      if (rows.length) {
        document.getElementById('biomarkerResults').innerHTML = `
          <table class="data-table">
            <thead><tr><th>Test</th><th>Value</th><th>Status</th></tr></thead>
            <tbody>${rows.map(([name, value]) => {
              const st = String(statuses[name] || '').toLowerCase();
              const cls = (st === 'high' || st === 'low') ? 'badge-danger' : 'badge-success';
              return `<tr>
                <td>${escapeHtml(BIOMARKER_LABELS[name] || name)}</td>
                <td>${escapeHtml(String(value))}</td>
                <td><span class="badge ${cls}">${escapeHtml(st || 'normal')}</span></td>
              </tr>`;
            }).join('')}</tbody>
          </table>
          ${(resp.extraction_warnings || []).length ? `<div class="alert alert-warning">${
            resp.extraction_warnings.map((w) => escapeHtml(w)).join('<br>')}</div>` : ''}
          <p class="field-help">
            Values read automatically from your report. Check them against the
            original — extraction is not perfect, and only your doctor can
            interpret them.
          </p>
          <div class="form-row form-row-2" style="align-items:end;">
            <div class="form-group"><label for="reportDate">Date of the test</label>
              <input type="date" id="reportDate" max="${todayIST()}" value="${todayIST()}" /></div>
            <div class="form-group"><button type="button" class="btn btn-secondary" id="saveReportValuesBtn">
              I have checked these — save to my record</button></div>
          </div>`;
        // Stored only on confirmation, dated to the test, so trends are real.
        document.getElementById('saveReportValuesBtn').addEventListener('click', async (ev) => {
          const saved = await postJSON('/api/observations', {
            source: 'report',
            effective_date: document.getElementById('reportDate').value || null,
            values: Object.fromEntries(rows),
          });
          if (saved) {
            toast.success(`${saved.stored.length} results saved. See them in Insights.`);
            ev.target.disabled = true;
          }
        });
      }

      const findings = resp.findings || [];
      document.getElementById('inferredConditions').innerHTML = findings.length
        ? `<div class="alert alert-info" style="margin-top:0.8rem;">
             <strong>To discuss with your doctor:</strong>
             <ul>${findings.map((f) => `<li>${escapeHtml(f)}</li>`).join('')}</ul>
             <small>These are readings, not diagnoses. Tick a condition below only if a
             doctor has told you that you have it.</small>
           </div>`
        : '';
    } catch (err) {
      errorState(document.getElementById('biomarkerResults'), err,
        () => document.getElementById('extractBiomarkersBtn').click());
    } finally {
      restore();
    }
  });

  /* ── Save ────────────────────────────────────────────────────────── */

  document.getElementById('saveProfileBtn').addEventListener('click', async () => {
    const occupation = document.getElementById('profileOccupation').value.trim();
    if (occupation.length < 2) {
      toast.warning('Please enter your occupation — it helps estimate your activity level.');
      document.getElementById('profileOccupation').focus();
      return;
    }

    const diseases = [];
    document.querySelectorAll('#diseaseCheckboxes input:checked')
      .forEach((cb) => diseases.push(cb.value));
    const otherText = document.getElementById('otherDiseases').value.trim();
    otherText.split(',').map((s) => s.trim()).filter(Boolean)
      .forEach((d) => diseases.push(d));

    const medsText = document.getElementById('medications').value.trim();
    const medications = medsText.split(',').map((m) => m.trim()).filter(Boolean);

    const gender = genderEl.value;
    const showLifeStage = document.getElementById('lifeStageGroup').style.display !== 'none';

    const name = document.getElementById('profileName')?.value.trim() || '';
    const goal = document.getElementById('profileGoal')?.value || 'maintain_weight';

    state.healthProfile = {
      name,
      goal,
      age: Number(ageEl.value),
      gender,
      occupation,
      height_cm: Number(heightEl.value),
      weight_kg: Number(weightEl.value),
      activity_level: document.getElementById('profileActivity').value,
      bmr_equation: document.querySelector('input[name="bmrEquation"]:checked')?.value
        || 'icmr_nin_who_fao_unu',
      diseases,
      medications,
      // Sent flat AND nested: the backend accepts either, but nesting is the
      // canonical shape. Previously only the flat keys were sent and the
      // backend silently ignored them, so every smoker was treated as a
      // non-smoker.
      smoking: document.getElementById('profileSmoking').value,
      alcohol: document.getElementById('profileAlcohol').value,
      tobacco: document.getElementById('profileTobacco').value,
      addictions: {
        smoking: document.getElementById('profileSmoking').value,
        alcohol: document.getElementById('profileAlcohol').value,
        tobacco: document.getElementById('profileTobacco').value,
      },
      pregnant: showLifeStage && document.getElementById('profilePregnant').checked,
      lactating: showLifeStage && document.getElementById('profileLactating').checked,
      otherDiseases: otherText,
      // Measured values from an uploaded report: eGFR, potassium, glucose and
      // haemoglobin drive kidney rules and the safety checks on the server.
      ...(state.labsForProfile ? { labs: compactLabs(state.labsForProfile) }
        : (state.healthProfile?.labs ? { labs: state.healthProfile.labs } : {})),
    };

    state.nutrientResponse = null;   // profile changed: old targets are stale
    // Saved on the server so a reload does not lose it. A rejected profile
    // (e.g. an implausible BMI) is reported by putJSON and the step stays put.
    const saved = await putJSON('/api/profile', {
      health_profile: state.healthProfile,
      preference_profile: state.preferenceProfile && Object.keys(state.preferenceProfile).length
        ? state.preferenceProfile : null,
    });
    if (!saved) return;
    state.nutrientResponse = saved.nutrients;
    goToStep(2);
  });

  function compactLabs(labs) {
    return Object.fromEntries(Object.entries(labs).filter(([, v]) => v !== null && v !== undefined));
  }

  function addictionSelect(id, label, current) {
    return `
      <div class="form-group">
        <label for="${id}">${escapeHtml(label)}</label>
        <select id="${id}">
          ${ADDICTION_OPTIONS.map(([val, key]) =>
            `<option value="${val}" ${current === val ? 'selected' : ''}>${escapeHtml(t(key))}</option>`
          ).join('')}
        </select>
      </div>`;
  }
}

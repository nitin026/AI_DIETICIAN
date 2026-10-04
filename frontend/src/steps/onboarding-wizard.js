/**
 * src/steps/onboarding-wizard.js
 * 4-Step Profile Setup & Onboarding Flow for new users.
 */

import { postJSON, putJSON, escapeHtml, toast } from '../api.js';
import { getCurrentUser, updateCurrentUser } from '../session.js';
import { state } from '../state.js';

export function renderOnboarding(root, onComplete) {
  let step = 1;
  const totalSteps = 4;
  const currentUser = getCurrentUser() || {};

  // No pre-filled body. The defaults used to be 28 years, male, 170 cm,
  // 70 kg, so pressing Continue four times produced a plausible profile that
  // was not the user's. Required fields are checked before moving on.
  const formData = {
    name: currentUser.name || '',
    age: '',
    gender: '',
    pregnant: false,
    pregnancy_trimester: '',
    lactating: false,
    lactation_months: '',
    height_cm: '',
    weight_kg: '',
    waist_cm: '',
    family_history_diabetes: '',
    activity_level: '',
    goal: 'maintain_weight',
    smoking: 'never',
    alcohol: 'never',
    tobacco: 'never',
    dietary_preference: 'vegetarian',
    regional_cuisine: 'North Indian',
    fasting_mode: 'none',
    fasting_days: [],
    household_size: '',
    cook: '',
    budget: 'medium',
    likes: [],
    dislikes: [],
    allergies: [],
    diseases: [],
    medications: [],
  };

  function render() {
    const progressPct = Math.round((step / totalSteps) * 100);

    root.innerHTML = `
      <div class="onboarding-container" style="max-width:620px;margin:1.5rem auto;padding:1rem;">
        <!-- Header & Progress -->
        <div class="section-card" style="padding:1.5rem;margin-bottom:1rem;text-align:center;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.75rem;">
            <span style="font-weight:700;color:var(--primary);font-size:0.95rem;">Step ${step} of ${totalSteps}</span>
            <span style="font-size:0.85rem;color:var(--text-muted);">${progressPct}% completed</span>
          </div>
          <div style="width:100%;height:8px;background:var(--border-subtle);border-radius:var(--radius-pill);overflow:hidden;">
            <div style="width:${progressPct}%;height:100%;background:var(--primary);border-radius:var(--radius-pill);transition:width 0.3s ease;"></div>
          </div>
          <h2 style="margin:1rem 0 0.25rem 0;font-size:1.4rem;">
            ${getStepTitle(step)}
          </h2>
          <p style="margin:0;color:var(--text-secondary);font-size:0.9rem;">
            ${getStepSubtitle(step)}
          </p>
        </div>

        <!-- Step Form Card -->
        <div class="section-card" style="padding:1.75rem;">
          <form id="onboardingForm" novalidate>
            <div id="stepContent">
              ${renderStepContent(step)}
            </div>

            <!-- Navigation Buttons -->
            <div style="display:flex;justify-content:space-between;margin-top:2rem;padding-top:1rem;border-top:1px solid var(--border-subtle);">
              ${step > 1 ? `
                <button type="button" id="prevBtn" class="btn btn-secondary">
                  ← Back
                </button>
              ` : `<div></div>`}

              <button type="submit" id="nextBtn" class="btn btn-primary" style="display:flex;align-items:center;gap:0.5rem;">
                <span>${step === totalSteps ? 'Calculate Nutrition Targets & Finish 🚀' : 'Continue →'}</span>
                <span id="onboardSpinner" class="spinner" style="display:none;width:16px;height:16px;"></span>
              </button>
            </div>
          </form>
        </div>
      </div>
    `;

    attachEvents();
  }

  function getStepTitle(currentStep) {
    switch (currentStep) {
      case 1: return 'Personal Information';
      case 2: return 'Body Details & Metrics';
      case 3: return 'Activity & Fitness Goal';
      case 4: return 'Diet & Food Preferences';
      default: return 'Profile Setup';
    }
  }

  function getStepSubtitle(currentStep) {
    switch (currentStep) {
      case 1: return 'Tell us about yourself so we can personalize your nutrition.';
      case 2: return 'We use your height and weight to calculate your metabolic rate & BMI.';
      case 3: return 'How active are you, and what would you like to achieve?';
      case 4: return 'Select your diet style, authentic foods you enjoy, and any allergies.';
      default: return '';
    }
  }

  function renderStepContent(currentStep) {
    if (currentStep === 1) {
      return `
        <div class="form-group" style="margin-bottom:1.25rem;">
          <label for="onboardName" style="display:block;margin-bottom:0.35rem;font-weight:600;">Your Name</label>
          <input type="text" id="onboardName" class="form-control" value="${escapeHtml(formData.name)}" required
                 placeholder="e.g. Rahul" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
        </div>

        <div class="form-group" style="margin-bottom:1.25rem;">
          <label for="onboardAge" style="display:block;margin-bottom:0.35rem;font-weight:600;">Age (years)</label>
          <input type="number" id="onboardAge" class="form-control" value="${escapeHtml(String(formData.age ?? ''))}" min="10" max="110" required
                 style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
          <small class="text-muted" style="font-size:0.8rem;">Used to determine ICMR-NIN metabolic baselines.</small>
        </div>

        <div class="form-group" style="margin-bottom:1.25rem;">
          <label for="onboardGender" style="display:block;margin-bottom:0.35rem;font-weight:600;">Biological Sex</label>
          <select id="onboardGender" class="form-control" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);">
            <option value="" ${formData.gender === '' ? 'selected' : ''} disabled>Select…</option>
            <option value="male" ${formData.gender === 'male' ? 'selected' : ''}>Male</option>
            <option value="female" ${formData.gender === 'female' ? 'selected' : ''}>Female</option>
            <option value="other" ${formData.gender === 'other' ? 'selected' : ''}>Other</option>
          </select>
        </div>

        <div id="lifeStageBox" ${formData.gender === 'female' ? '' : 'hidden'} style="margin-bottom:1.25rem;">
          <label style="display:flex;gap:8px;align-items:center;margin-bottom:0.5rem;">
            <input type="checkbox" id="onboardPregnant" ${formData.pregnant ? 'checked' : ''} /> I am pregnant
          </label>
          <select id="onboardTrimester" class="form-control" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);margin-bottom:0.75rem;">
            <option value="">Trimester (if pregnant)</option>
            <option value="1" ${String(formData.pregnancy_trimester) === '1' ? 'selected' : ''}>1st trimester (weeks 1–13)</option>
            <option value="2" ${String(formData.pregnancy_trimester) === '2' ? 'selected' : ''}>2nd trimester (weeks 14–27)</option>
            <option value="3" ${String(formData.pregnancy_trimester) === '3' ? 'selected' : ''}>3rd trimester (week 28 on)</option>
          </select>
          <label style="display:flex;gap:8px;align-items:center;margin-bottom:0.5rem;">
            <input type="checkbox" id="onboardLactating" ${formData.lactating ? 'checked' : ''} /> I am breastfeeding
          </label>
          <input type="number" id="onboardLactationMonths" class="form-control" min="0" max="36" inputmode="numeric"
                 placeholder="Months since delivery (if breastfeeding)" value="${escapeHtml(String(formData.lactation_months ?? ''))}" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
          <small class="text-muted">Pregnancy and breastfeeding raise energy and protein needs (ICMR-NIN 2020); no weight-loss plan is made during them.</small>
        </div>
      `;
    }

    if (currentStep === 2) {
      const hcm = Number(formData.height_cm) || 0;
      const wkg = Number(formData.weight_kg) || 0;
      const inches = hcm / 2.54;
      const feetInches = hcm ? `≈ ${Math.floor(inches / 12)}′ ${Math.round(inches % 12)}″` : '';
      // No BMI until both numbers are entered (it used to assume 170 cm / 70 kg).
      const bmi = hcm && wkg ? wkg / ((hcm / 100) ** 2) : NaN;

      let cat = 'Enter height and weight', cls = 'badge-info';
      if (!Number.isFinite(bmi)) { /* keep the prompt */ }
      else if (bmi < 18.5) { cat = 'Underweight'; cls = 'badge-warning'; }
      else if (bmi < 23.0) { cat = 'Healthy'; cls = 'badge-success'; }
      else if (bmi < 25.0) { cat = 'Overweight'; cls = 'badge-warning'; }
      else { cat = 'Obese'; cls = 'badge-danger'; }

      return `
        <div class="form-group" style="margin-bottom:1.25rem;">
          <div style="display:flex;justify-content:space-between;">
            <label for="onboardHeight" style="font-weight:600;">Height (cm)</label>
            <span id="onboardHeightFt" style="color:var(--primary);font-weight:600;font-size:0.9rem;">${feetInches}</span>
          </div>
          <input type="number" id="onboardHeight" class="form-control" value="${escapeHtml(String(formData.height_cm ?? ''))}" min="60" max="250" required
                 style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
        </div>

        <div class="form-group" style="margin-bottom:1.5rem;">
          <label for="onboardWeight" style="display:block;margin-bottom:0.35rem;font-weight:600;">Weight (kg)</label>
          <input type="number" id="onboardWeight" class="form-control" value="${escapeHtml(String(formData.weight_kg ?? ''))}" min="20" max="250" step="0.5" required
                 style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
        </div>

        <div class="form-group" style="margin-bottom:1.25rem;">
          <label for="onboardWaist" style="display:block;margin-bottom:0.35rem;font-weight:600;">Waist (cm, optional)</label>
          <input type="number" id="onboardWaist" class="form-control" min="40" max="250" step="0.5" inputmode="decimal"
                 value="${escapeHtml(String(formData.waist_cm ?? ''))}" placeholder="Measure at the navel, breathing out" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
          <small class="text-muted">For Indians, waist predicts diabetes and heart risk better than BMI alone (risk rises at 90 cm for men, 80 cm for women).</small>
        </div>

        <div class="form-group" style="margin-bottom:1.25rem;">
          <label for="onboardFamilyHistory" style="display:block;margin-bottom:0.35rem;font-weight:600;">Does a parent have diabetes?</label>
          <select id="onboardFamilyHistory" class="form-control" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);">
            <option value="" ${formData.family_history_diabetes === '' ? 'selected' : ''}>Prefer not to say / don't know</option>
            <option value="none" ${formData.family_history_diabetes === 'none' ? 'selected' : ''}>No</option>
            <option value="one_parent" ${formData.family_history_diabetes === 'one_parent' ? 'selected' : ''}>One parent</option>
            <option value="both_parents" ${formData.family_history_diabetes === 'both_parents' ? 'selected' : ''}>Both parents</option>
          </select>
        </div>

        <!-- Live BMI Preview -->
        <div id="onboardBmiCard" style="background:var(--bg-subtle);padding:1.25rem;border-radius:var(--radius-md);border:1px solid var(--border-subtle);">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:0.5rem;">
            <span style="font-weight:600;">Calculated BMI:</span>
            <span id="onboardBmiValue" style="font-size:1.4rem;font-weight:700;">${Number.isFinite(bmi) ? bmi.toFixed(1) : "—"}</span>
            <span id="onboardBmiBadge" class="badge ${cls}">${cat}</span>
          </div>
          <p style="font-size:0.8rem;color:var(--text-secondary);margin:0;line-height:1.4;">
            Using Asian-Indian cut-offs (healthy 18.5–22.9, overweight 23.0–24.9), which are calibrated lower than WHO global standards because health risks rise at lower BMIs in South Asians.
          </p>
        </div>
      `;
    }

    if (currentStep === 3) {
      return `
        <div class="form-group" style="margin-bottom:1.5rem;">
          <label for="onboardActivity" style="display:block;margin-bottom:0.5rem;font-weight:600;">Daily Activity Level</label>
          <select id="onboardActivity" class="form-control" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);">
            <option value="" ${formData.activity_level === '' ? 'selected' : ''} disabled>Select…</option>
            <option value="sedentary" ${formData.activity_level === 'sedentary' ? 'selected' : ''}>Sedentary (Desk job, minimal physical exercise)</option>
            <option value="lightly_active" ${formData.activity_level === 'lightly_active' ? 'selected' : ''}>Lightly Active (Light exercise 1-3 days/week)</option>
            <option value="moderately_active" ${formData.activity_level === 'moderately_active' ? 'selected' : ''}>Moderately Active (Moderate exercise 3-5 days/week)</option>
            <option value="very_active" ${formData.activity_level === 'very_active' ? 'selected' : ''}>Very Active (Hard training 6-7 days/week)</option>
            <option value="extra_active" ${formData.activity_level === 'extra_active' ? 'selected' : ''}>Extra Active (Physical labor job or athlete)</option>
          </select>
        </div>

        <div class="form-group" style="margin-bottom:1rem;">
          <label style="display:block;margin-bottom:0.75rem;font-weight:600;">Your Primary Goal</label>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:0.75rem;">
            <label class="goal-option" style="cursor:pointer;padding:1rem;border:2px solid ${formData.goal === 'lose_weight' ? 'var(--primary)' : 'var(--border-subtle)'};border-radius:var(--radius-md);background:${formData.goal === 'lose_weight' ? 'var(--primary-soft)' : 'var(--bg-card)'};">
              <input type="radio" name="goalRadio" value="lose_weight" ${formData.goal === 'lose_weight' ? 'checked' : ''} style="display:none;" />
              <div style="font-size:1.5rem;margin-bottom:0.25rem;">📉</div>
              <strong style="display:block;">Lose Weight</strong>
              <small style="color:var(--text-secondary);font-size:0.8rem;">Healthy calorie deficit with high protein retention.</small>
            </label>

            <label class="goal-option" style="cursor:pointer;padding:1rem;border:2px solid ${formData.goal === 'maintain_weight' ? 'var(--primary)' : 'var(--border-subtle)'};border-radius:var(--radius-md);background:${formData.goal === 'maintain_weight' ? 'var(--primary-soft)' : 'var(--bg-card)'};">
              <input type="radio" name="goalRadio" value="maintain_weight" ${formData.goal === 'maintain_weight' ? 'checked' : ''} style="display:none;" />
              <div style="font-size:1.5rem;margin-bottom:0.25rem;">⚖️</div>
              <strong style="display:block;">Maintain Weight</strong>
              <small style="color:var(--text-secondary);font-size:0.8rem;">Balanced nutrition matching daily energy burn.</small>
            </label>

            <label class="goal-option" style="cursor:pointer;padding:1rem;border:2px solid ${formData.goal === 'gain_muscle' ? 'var(--primary)' : 'var(--border-subtle)'};border-radius:var(--radius-md);background:${formData.goal === 'gain_muscle' ? 'var(--primary-soft)' : 'var(--bg-card)'};">
              <input type="radio" name="goalRadio" value="gain_muscle" ${formData.goal === 'gain_muscle' ? 'checked' : ''} style="display:none;" />
              <div style="font-size:1.5rem;margin-bottom:0.25rem;">💪</div>
              <strong style="display:block;">Build Muscle</strong>
              <small style="color:var(--text-secondary);font-size:0.8rem;">Moderate surplus & elevated protein for hypertrophy.</small>
            </label>

            <label class="goal-option" style="cursor:pointer;padding:1rem;border:2px solid ${formData.goal === 'gain_weight' ? 'var(--primary)' : 'var(--border-subtle)'};border-radius:var(--radius-md);background:${formData.goal === 'gain_weight' ? 'var(--primary-soft)' : 'var(--bg-card)'};">
              <input type="radio" name="goalRadio" value="gain_weight" ${formData.goal === 'gain_weight' ? 'checked' : ''} style="display:none;" />
              <div style="font-size:1.5rem;margin-bottom:0.25rem;">📈</div>
              <strong style="display:block;">Gain Weight</strong>
              <small style="color:var(--text-secondary);font-size:0.8rem;">Calorie surplus to reach a healthier body weight.</small>
            </label>
          </div>
        </div>

        <div class="form-group" style="margin-bottom:1rem;">
          <label for="onboardMeds" style="display:block;margin-bottom:0.35rem;font-weight:600;">Medicines you take regularly (optional)</label>
          <input type="text" id="onboardMeds" class="form-control" placeholder="e.g. Glycomet 500, Thyronorm 50, Telma 40"
                 value="${escapeHtml(formData.medications.join(', '))}" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
          <small class="text-muted">Brand names are fine. Some medicines change what and when you should eat.</small>
        </div>

        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:0.75rem;margin-bottom:1rem;">
          ${[['onboardSmoking', 'Smoking', 'smoking'], ['onboardAlcohol', 'Alcohol', 'alcohol'], ['onboardTobacco', 'Gutka / chewing tobacco', 'tobacco']].map(([id, label, key]) => `
            <div class="form-group">
              <label for="${id}" style="display:block;margin-bottom:0.35rem;font-weight:600;">${label}</label>
              <select id="${id}" class="form-control" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);">
                ${['never', 'monthly', 'weekly', 'daily'].map((v) => `<option value="${v}" ${formData[key] === v ? 'selected' : ''}>${v[0].toUpperCase() + v.slice(1)}</option>`).join('')}
              </select>
            </div>`).join('')}
        </div>
      `;
    }

    if (currentStep === 4) {
      return `
        <div class="form-group" style="margin-bottom:1.25rem;">
          <label for="onboardDiet" style="display:block;margin-bottom:0.35rem;font-weight:600;">Dietary Preference</label>
          <select id="onboardDiet" class="form-control" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);">
            <option value="vegetarian" ${formData.dietary_preference === 'vegetarian' ? 'selected' : ''}>Vegetarian (No meat/fish/eggs)</option>
            <option value="eggetarian" ${formData.dietary_preference === 'eggetarian' ? 'selected' : ''}>Eggetarian (Vegetarian + Eggs)</option>
            <option value="non_vegetarian" ${formData.dietary_preference === 'non_vegetarian' ? 'selected' : ''}>Non-Vegetarian (Includes chicken/fish/meat)</option>
            <option value="vegan" ${formData.dietary_preference === 'vegan' ? 'selected' : ''}>Vegan (100% plant-based, no dairy)</option>
            <option value="jain" ${formData.dietary_preference === 'jain' ? 'selected' : ''}>Jain (no onion, garlic, root vegetables, honey)</option>
            <option value="sattvic" ${formData.dietary_preference === 'sattvic' ? 'selected' : ''}>Sattvic (vegetarian, no onion or garlic)</option>
            <option value="pescatarian" ${formData.dietary_preference === 'pescatarian' ? 'selected' : ''}>Pescatarian (fish and eggs, no meat)</option>
            <option value="halal" ${formData.dietary_preference === 'halal' ? 'selected' : ''}>Halal (no pork or alcohol)</option>
          </select>
        </div>

        <div class="form-group" style="margin-bottom:1.25rem;">
          <label for="onboardCuisine" style="display:block;margin-bottom:0.35rem;font-weight:600;">Regional Cuisine</label>
          <select id="onboardCuisine" class="form-control" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);">
            <option value="North Indian" ${formData.regional_cuisine === 'North Indian' ? 'selected' : ''}>North Indian (Roti, Dal, Paneer, Sabzi)</option>
            <option value="South Indian" ${formData.regional_cuisine === 'South Indian' ? 'selected' : ''}>South Indian (Rice, Sambar, Idli, Dosa)</option>
            <option value="West Indian / Gujarati / Maharashtrian" ${formData.regional_cuisine.includes('West') ? 'selected' : ''}>West Indian / Maharashtrian / Gujarati</option>
            <option value="East Indian / Bengali" ${formData.regional_cuisine.includes('East') ? 'selected' : ''}>East Indian / Bengali</option>
            ${['Punjabi', 'Rajasthani', 'Gujarati', 'Maharashtrian', 'Goan', 'Kerala', 'Tamil', 'Andhra / Telangana', 'Karnataka', 'Odia', 'Bihari', 'Assamese / North-East', 'Kashmiri', 'Pan-Indian']
              .map((c) => `<option value="${c}" ${formData.regional_cuisine === c ? 'selected' : ''}>${c}</option>`).join('')}
          </select>
        </div>

        <div class="form-group" style="margin-bottom:1.25rem;">
          <label for="onboardFasting" style="display:block;margin-bottom:0.35rem;font-weight:600;">Do you keep fasts?</label>
          <select id="onboardFasting" class="form-control" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);">
            ${[['none', 'No'], ['weekly_vrat', 'Weekly vrat (e.g. Monday / Thursday)'], ['ekadashi', 'Ekadashi'], ['navratri', 'Navratri (now)'], ['ramadan', 'Ramadan (now)']]
              .map(([v, l]) => `<option value="${v}" ${formData.fasting_mode === v ? 'selected' : ''}>${l}</option>`).join('')}
          </select>
          <div id="fastingDaysBox" ${formData.fasting_mode === 'weekly_vrat' ? '' : 'hidden'} style="display:flex;flex-wrap:wrap;gap:6px;margin-top:0.5rem;">
            ${['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'].map((d) => `
              <label style="display:flex;gap:4px;align-items:center;font-size:0.85rem;">
                <input type="checkbox" class="fasting-day" value="${d}" ${formData.fasting_days.includes(d) ? 'checked' : ''} /> ${d.slice(0, 3)}
              </label>`).join('')}
          </div>
          <small class="text-muted">On fasting days the plan uses vrat foods. With diabetes medicines, talk to your doctor before fasting.</small>
        </div>

        <div style="display:grid;grid-template-columns:1fr 1fr;gap:0.75rem;margin-bottom:1.25rem;">
          <div class="form-group">
            <label for="onboardCook" style="display:block;margin-bottom:0.35rem;font-weight:600;">Who cooks?</label>
            <select id="onboardCook" class="form-control" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);">
              ${[['', 'Select…'], ['self', 'I do'], ['family', 'Family member'], ['cook_or_maid', 'Cook / maid'], ['hostel_or_mess', 'Hostel / mess'], ['tiffin', 'Tiffin service'], ['eating_out', 'Mostly eat out']]
                .map(([v, l]) => `<option value="${v}" ${formData.cook === v ? 'selected' : ''}>${l}</option>`).join('')}
            </select>
          </div>
          <div class="form-group">
            <label for="onboardHousehold" style="display:block;margin-bottom:0.35rem;font-weight:600;">People in household</label>
            <input type="number" id="onboardHousehold" class="form-control" min="1" max="20" inputmode="numeric"
                   value="${escapeHtml(String(formData.household_size ?? ''))}" style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
          </div>
        </div>

        <div class="form-group" style="margin-bottom:1.25rem;">
          <label for="onboardAllergies" style="display:block;margin-bottom:0.35rem;font-weight:600;">Allergies / Intolerances (Optional)</label>
          <input type="text" id="onboardAllergies" class="form-control" placeholder="e.g. peanuts, dairy, gluten (comma separated)"
                 value="${escapeHtml(formData.allergies.join(', '))}"
                 style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
        </div>

        <div class="form-group" style="margin-bottom:1rem;">
          <label for="onboardDiseases" style="display:block;margin-bottom:0.35rem;font-weight:600;">Health Restrictions / Conditions (Optional)</label>
          <input type="text" id="onboardDiseases" class="form-control" placeholder="e.g. type-2 diabetes, hypertension, PCOS (comma separated)"
                 value="${escapeHtml(formData.diseases.join(', '))}"
                 style="width:100%;padding:0.75rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
        </div>
      `;
    }
  }

  function attachEvents() {
    const form = root.querySelector('#onboardingForm');
    const prevBtn = root.querySelector('#prevBtn');

    if (prevBtn) {
      prevBtn.addEventListener('click', () => {
        saveCurrentStepValues();
        if (step > 1) {
          step--;
          render();
        }
      });
    }

    if (step === 2) {
      const hInput = root.querySelector('#onboardHeight');
      const wInput = root.querySelector('#onboardWeight');
      const ftSpan = root.querySelector('#onboardHeightFt');
      const bmiVal = root.querySelector('#onboardBmiValue');
      const bmiBadge = root.querySelector('#onboardBmiBadge');

      function updateLiveBmi() {
        const h = Number(hInput.value) || 0;
        const w = Number(wInput.value) || 0;
        if (h > 0) {
          const inches = h / 2.54;
          ftSpan.textContent = `≈ ${Math.floor(inches / 12)}′ ${Math.round(inches % 12)}″`;
        }
        if (h > 0 && w > 0) {
          const bmi = w / ((h / 100) ** 2);
          bmiVal.textContent = bmi.toFixed(1);
          let cat = 'Healthy', cls = 'badge-success';
          if (bmi < 18.5) { cat = 'Underweight'; cls = 'badge-warning'; }
          else if (bmi < 23.0) { cat = 'Healthy'; cls = 'badge-success'; }
          else if (bmi < 25.0) { cat = 'Overweight'; cls = 'badge-warning'; }
          else { cat = 'Obese'; cls = 'badge-danger'; }
          bmiBadge.className = `badge ${cls}`;
          bmiBadge.textContent = cat;
        }
      }

      hInput.addEventListener('input', updateLiveBmi);
      wInput.addEventListener('input', updateLiveBmi);
    }

    if (step === 1) {
      root.querySelector('#onboardGender')?.addEventListener('change', (e) => {
        root.querySelector('#lifeStageBox').hidden = e.target.value !== 'female';
      });
    }

    if (step === 3) {
      root.querySelectorAll('input[name="goalRadio"]').forEach((radio) => {
        radio.addEventListener('change', (e) => {
          // Save the rest of the step first: re-rendering used to drop the
          // activity level the user had just chosen.
          saveCurrentStepValues();
          formData.goal = e.target.value;
          render();
        });
      });
    }

    if (step === 4) {
      root.querySelector('#onboardFasting')?.addEventListener('change', (e) => {
        root.querySelector('#fastingDaysBox').hidden = e.target.value !== 'weekly_vrat';
      });
    }

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      saveCurrentStepValues();
      const missing = missingRequired();
      if (missing) {
        toast.info(missing);
        return;
      }

      if (step < totalSteps) {
        step++;
        render();
        return;
      }

      // Final step submit: calculate targets and complete onboarding
      const submitBtn = root.querySelector('#nextBtn');
      const spinner = root.querySelector('#onboardSpinner');
      submitBtn.disabled = true;
      spinner.style.display = 'inline-block';

      try {
        const healthPayload = {
          name: formData.name,
          age: Number(formData.age),
          gender: formData.gender,
          height_cm: Number(formData.height_cm),
          weight_kg: Number(formData.weight_kg),
          ...(formData.waist_cm ? { waist_cm: Number(formData.waist_cm) } : {}),
          ...(formData.family_history_diabetes ? { family_history_diabetes: formData.family_history_diabetes } : {}),
          pregnant: formData.gender === 'female' && formData.pregnant,
          ...(formData.pregnant && formData.pregnancy_trimester ? { pregnancy_trimester: Number(formData.pregnancy_trimester) } : {}),
          lactating: formData.gender === 'female' && formData.lactating,
          ...(formData.lactating && formData.lactation_months !== '' ? { lactation_months: Number(formData.lactation_months) } : {}),
          addictions: { smoking: formData.smoking, alcohol: formData.alcohol, tobacco: formData.tobacco },
          activity_level: formData.activity_level,
          goal: formData.goal,
          diseases: formData.diseases,
          medications: formData.medications,
          // ICMR-NIN 2020, the equation the profile page itself recommends
          // for Indians. Onboarding used Mifflin-St Jeor.
          bmr_equation: 'icmr_nin_who_fao_unu',
        };

        const preferencePayload = {
          likes: formData.likes,
          dislikes: formData.dislikes,
          dietary_preference: formData.dietary_preference,
          allergies: formData.allergies,
          pantry_ingredients: [],
          budget: formData.budget,
          cooking_skill: 'intermediate',
          regional_cuisine: formData.regional_cuisine,
          fasting_mode: formData.fasting_mode,
          fasting_days: formData.fasting_mode === 'weekly_vrat' ? formData.fasting_days : [],
          ...(formData.household_size ? { household_size: Number(formData.household_size) } : {}),
          ...(formData.cook ? { cook: formData.cook } : {}),
        };

        // 1. Save the profile; the server computes the targets. This used to
        //    be done by posting a fake chat message, which cost a model call
        //    and left "Initialize my profile targets." in the conversation.
        const saved = await putJSON('/api/profile', {
          health_profile: healthPayload,
          preference_profile: preferencePayload,
        }, { throwOnError: true });
        const nutrientResp = saved?.nutrients;

        // 3. Complete onboarding on user account
        await postJSON('/api/auth/complete-onboarding', {}, { silent: true });
        updateCurrentUser({ onboarding_completed: true, name: formData.name });

        state.healthProfile = healthPayload;
        state.preferenceProfile = preferencePayload;
        state.nutrientResponse = nutrientResp;

        toast.success('Your personalized nutrition targets have been calculated!');
        if (typeof onComplete === 'function') {
          onComplete();
        }
      } catch (err) {
        console.error('Onboarding finalization failed:', err);
        toast.error(err.detail || err.message || 'Could not calculate targets. Please check your inputs.');
      } finally {
        submitBtn.disabled = false;
        spinner.style.display = 'none';
      }
    });
  }

  function saveCurrentStepValues() {
    if (step === 1) {
      formData.name = root.querySelector('#onboardName')?.value.trim() || formData.name;
      formData.age = root.querySelector('#onboardAge')?.value ?? formData.age;
      formData.gender = root.querySelector('#onboardGender')?.value || formData.gender;
      formData.pregnant = Boolean(root.querySelector('#onboardPregnant')?.checked);
      formData.pregnancy_trimester = root.querySelector('#onboardTrimester')?.value || '';
      formData.lactating = Boolean(root.querySelector('#onboardLactating')?.checked);
      formData.lactation_months = root.querySelector('#onboardLactationMonths')?.value ?? '';
    } else if (step === 2) {
      formData.height_cm = root.querySelector('#onboardHeight')?.value ?? formData.height_cm;
      formData.weight_kg = root.querySelector('#onboardWeight')?.value ?? formData.weight_kg;
      formData.waist_cm = root.querySelector('#onboardWaist')?.value ?? '';
      formData.family_history_diabetes = root.querySelector('#onboardFamilyHistory')?.value ?? '';
    } else if (step === 3) {
      formData.activity_level = root.querySelector('#onboardActivity')?.value || formData.activity_level;
      const checkedGoal = root.querySelector('input[name="goalRadio"]:checked');
      if (checkedGoal) formData.goal = checkedGoal.value;
      formData.medications = (root.querySelector('#onboardMeds')?.value || '').split(',').map((s) => s.trim()).filter(Boolean);
      formData.smoking = root.querySelector('#onboardSmoking')?.value || 'never';
      formData.alcohol = root.querySelector('#onboardAlcohol')?.value || 'never';
      formData.tobacco = root.querySelector('#onboardTobacco')?.value || 'never';
    } else if (step === 4) {
      formData.dietary_preference = root.querySelector('#onboardDiet')?.value || formData.dietary_preference;
      formData.regional_cuisine = root.querySelector('#onboardCuisine')?.value || formData.regional_cuisine;
      formData.fasting_mode = root.querySelector('#onboardFasting')?.value || 'none';
      formData.fasting_days = [...root.querySelectorAll('.fasting-day:checked')].map((el) => el.value);
      formData.household_size = root.querySelector('#onboardHousehold')?.value ?? '';
      formData.cook = root.querySelector('#onboardCook')?.value ?? '';
      const allergiesRaw = root.querySelector('#onboardAllergies')?.value || '';
      formData.allergies = allergiesRaw.split(',').map((s) => s.trim()).filter(Boolean);
      const diseasesRaw = root.querySelector('#onboardDiseases')?.value || '';
      formData.diseases = diseasesRaw.split(',').map((s) => s.trim()).filter(Boolean);
    }
  }

  /** The first missing required answer on this step, as a message, or ''. */
  function missingRequired() {
    if (step === 1) {
      if (!(Number(formData.age) >= 10 && Number(formData.age) <= 110)) return 'Please enter your age.';
      if (!formData.gender) return 'Please select your sex.';
    }
    if (step === 2) {
      if (!(Number(formData.height_cm) >= 60)) return 'Please enter your height in cm.';
      if (!(Number(formData.weight_kg) >= 20)) return 'Please enter your weight in kg.';
    }
    if (step === 3 && !formData.activity_level) return 'Please choose your activity level.';
    return '';
  }

  render();
}

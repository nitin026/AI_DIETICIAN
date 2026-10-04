/**
 * src/steps/dashboard-view.js
 * Main Landing Dashboard after login.
 * Displays Target vs Consumed vs Remaining for Calories & Macros, BMI, Goal, and AI Coach quick actions.
 */

import { getJSON, postJSON, postFileWithData, escapeHtml, toast } from '../api.js';
import { todayIST } from '../ui.js';
import { getCurrentUser } from '../session.js';
import { state } from '../state.js';

export function renderDashboard(root, onNavigate) {
  const nav = typeof onNavigate === 'function' ? onNavigate : (s) => (window.__goToStep ? window.__goToStep(s) : null);
  const user = getCurrentUser() || {};
  const userName = user.name || state.healthProfile?.name || 'Friend';
  const todayDate = new Date().toLocaleDateString('en-IN', {
    weekday: 'long',
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });

  root.innerHTML = `
    <div class="dashboard-wrapper" style="max-width:1080px;margin:0 auto;padding:1rem;">
      <!-- Welcome Banner -->
      <div class="section-card" style="padding:1.75rem;margin-bottom:1.5rem;background:linear-gradient(135deg, var(--bg-card) 0%, var(--bg-subtle) 100%);border-left:5px solid var(--primary);">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:1rem;">
          <div>
            <span style="font-size:0.85rem;color:var(--text-muted);font-weight:600;text-transform:uppercase;letter-spacing:0.5px;">${todayDate}</span>
            <h1 style="margin:0.25rem 0 0.5rem 0;font-size:1.8rem;">
              Welcome back, <span style="color:var(--primary);">${escapeHtml(userName)}</span> 👋
            </h1>
            <p style="margin:0;color:var(--text-secondary);font-size:0.95rem;">
              Personalized precision nutrition · ICMR-NIN 2024 · Metabolic & Gut Intelligence.
            </p>
          </div>
          <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
            <button type="button" id="dashSnapLogBtn" class="btn btn-primary" style="display:flex;align-items:center;gap:0.4rem;background:linear-gradient(135deg, #10b981 0%, #059669 100%);border:none;">
              <span>📸</span><span>Snap & Log Food</span>
            </button>
            <button type="button" id="dashMetabolicBtn" class="btn btn-secondary" style="display:flex;align-items:center;gap:0.4rem;">
              <span>🧬</span><span>Metabolic Lab</span>
            </button>
            <button type="button" id="dashChatBtn" class="btn btn-secondary" style="display:flex;align-items:center;gap:0.4rem;">
              <span>💬</span><span>Ask AI Coach</span>
            </button>
          </div>
        </div>
      </div>

      <!-- Loading Placeholder -->
      <div id="dashLoading" style="text-align:center;padding:2rem;">
        <span class="spinner" style="width:28px;height:28px;margin-bottom:0.75rem;"></span>
        <p class="text-muted">Loading your personalized nutrition dashboard…</p>
      </div>

      <!-- Main Dashboard Grid -->
      <div id="dashContent" style="display:none;"></div>
    </div>
  `;

  // Attach topbar quick action buttons
  root.querySelector('#dashChatBtn')?.addEventListener('click', () => nav(6));
  root.querySelector('#dashMetabolicBtn')?.addEventListener('click', () => nav(12));
  root.querySelector('#dashSnapLogBtn')?.addEventListener('click', () => openSnapLogModal(nav, loadDashboardData));

  loadDashboardData();

  async function loadDashboardData() {
    try {
      // Without a profile there is nothing true to show. This used to render
      // 2000 kcal and a BMI from 170 cm / 70 kg, so everyone was "Overweight".
      if (!state.healthProfile?.weight_kg || !state.healthProfile?.height_cm) {
        root.querySelector('#dashLoading').style.display = 'none';
        const content = root.querySelector('#dashContent');
        content.style.display = 'block';
        content.innerHTML = `
          <div class="section-card" style="text-align:center;">
            <h2>Complete your profile</h2>
            <p class="text-muted">Your targets are calculated from your age, height, weight,
              activity and health. Add them to see your day.</p>
            <button type="button" class="btn btn-primary" id="dashGoProfile">Set up my profile</button>
          </div>`;
        content.querySelector('#dashGoProfile')?.addEventListener('click', () => nav?.(1));
        return;
      }
      // 1. Fetch adherence logs for today and gut diversity in parallel
      const [rawAdherence, rawGut] = await Promise.all([
        getJSON(`/adherence/${encodeURIComponent(state.userId)}`),
        getJSON(`/api/metabolic/gut-diversity/${encodeURIComponent(state.userId)}`).catch(() => null)
      ]);
      const adherence = Array.isArray(rawAdherence) ? rawAdherence : (rawAdherence?.items || []);
      const todayStr = todayIST();
      const todayLogs = adherence.filter((r) => String(r.date || '').startsWith(todayStr));

      // Calculate consumed
      const consumed = {
        calories: todayLogs.reduce((sum, r) => sum + (Number(r.calories) || 0), 0),
        protein_g: todayLogs.reduce((sum, r) => sum + (Number(r.protein_g) || 0), 0),
        carbs_g: todayLogs.reduce((sum, r) => sum + (Number(r.carbs_g) || 0), 0),
        fat_g: todayLogs.reduce((sum, r) => sum + (Number(r.fat_g) || 0), 0),
        water_ml: todayLogs.reduce((sum, r) => sum + (Number(r.water_ml || r.hydration_ml) || 0), 0),
      };

      // 2. Gut Diversity data
      // No invented fallback: a failed call or an empty log shows "not yet
      // measured", never a sample week presented as the user's own.
      const gut = rawGut || { status: 'not_assessed', unique_plants_count: null };
      const gutAssessed = gut.status !== 'not_assessed' && Number.isFinite(gut.unique_plants_count);

      // 2. Ensure nutrient targets are loaded
      let targets = state.nutrientResponse?.daily_targets;
      let fullNutrientData = state.nutrientResponse;

      if (!targets && state.healthProfile && state.healthProfile.weight_kg) {
        fullNutrientData = await postJSON('/predict-nutrients', {
          health_profile: state.healthProfile,
          preference_profile: state.preferenceProfile || {},
        });
        state.nutrientResponse = fullNutrientData;
        targets = fullNutrientData?.daily_targets;
      }

      if (!targets) {
        throw new Error('Your targets could not be calculated just now.');
      }
      const tCal = Math.round(Number(targets.calories));
      const tProt = Math.round(Number(targets.protein_g));
      const tCarb = Math.round(Number(targets.carbs_g));
      const tFat = Math.round(Number(targets.fat_g));

      const cCal = Math.round(consumed.calories);
      const cProt = Math.round(consumed.protein_g);
      const cCarb = Math.round(consumed.carbs_g);
      const cFat = Math.round(consumed.fat_g);

      const rCal = Math.max(0, tCal - cCal);
      const rProt = Math.max(0, tProt - cProt);
      const rCarb = Math.max(0, tCarb - cCarb);
      const rFat = Math.max(0, tFat - cFat);

      const calPct = Math.min(100, Math.round((cCal / (tCal || 1)) * 100));

      // BMI & Profile Info
      const hcm = Number(state.healthProfile.height_cm);
      const wkg = Number(state.healthProfile.weight_kg);
      const bmi = wkg / ((hcm / 100) ** 2);

      let bmiCat = 'Healthy', bmiCls = 'badge-success';
      if (bmi < 18.5) { bmiCat = 'Underweight'; bmiCls = 'badge-warning'; }
      else if (bmi < 23.0) { bmiCat = 'Healthy'; bmiCls = 'badge-success'; }
      else if (bmi < 25.0) { bmiCat = 'Overweight'; bmiCls = 'badge-warning'; }
      else { bmiCat = 'Obese'; bmiCls = 'badge-danger'; }

      const goalLabel = formatGoalLabel(state.healthProfile?.goal || 'maintain_weight');

      const contentDiv = root.querySelector('#dashContent');
      const loadingDiv = root.querySelector('#dashLoading');

      contentDiv.innerHTML = `
        <!-- MACRO SUMMARY SECTION: TARGET, CONSUMED, REMAINING -->
        <div style="margin-bottom:1.5rem;">
          <h2 style="font-size:1.15rem;margin-bottom:0.75rem;display:flex;align-items:center;gap:0.5rem;">
            <span>🎯 Today's Nutrition Progress</span>
            <span style="font-size:0.8rem;font-weight:normal;color:var(--text-muted);">(Target vs Consumed vs Remaining)</span>
          </h2>

          <div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(240px, 1fr));gap:1rem;">
            <!-- Calories Card -->
            <div class="section-card" style="padding:1.25rem;border-top:4px solid var(--primary);">
              <div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:0.5rem;">
                <strong style="font-size:1rem;color:var(--text-secondary);">🔥 Energy (Calories)</strong>
                <span class="badge ${calPct > 105 ? 'badge-danger' : calPct >= 90 ? 'badge-success' : 'badge-warning'}">${calPct}% consumed</span>
              </div>
              <div style="font-size:1.8rem;font-weight:700;margin-bottom:0.5rem;color:var(--text-primary);">
                ${cCal} <span style="font-size:1rem;font-weight:normal;color:var(--text-muted);">/ ${tCal} kcal</span>
              </div>
              <!-- Progress Bar -->
              <div style="width:100%;height:8px;background:var(--border-subtle);border-radius:var(--radius-pill);overflow:hidden;margin-bottom:0.75rem;">
                <div style="width:${calPct}%;height:100%;background:var(--primary);border-radius:var(--radius-pill);"></div>
              </div>
              <div style="display:flex;justify-content:space-between;font-size:0.85rem;color:var(--text-secondary);border-top:1px dashed var(--border-subtle);padding-top:0.5rem;">
                <span>Target: <strong>${tCal} kcal</strong></span>
                <span>Remaining: <strong style="color:var(--primary);">${rCal} kcal</strong></span>
              </div>
            </div>

            <!-- Protein Card -->
            <div class="section-card" style="padding:1.25rem;border-top:4px solid #3b82f6;">
              <div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:0.5rem;">
                <strong style="font-size:1rem;color:var(--text-secondary);">🍗 Protein</strong>
                <span class="badge ${cProt >= tProt ? 'badge-success' : 'badge-warning'}">${Math.round((cProt / (tProt || 1)) * 100)}%</span>
              </div>
              <div style="font-size:1.8rem;font-weight:700;margin-bottom:0.5rem;color:var(--text-primary);">
                ${cProt} <span style="font-size:1rem;font-weight:normal;color:var(--text-muted);">/ ${tProt} g</span>
              </div>
              <div style="width:100%;height:8px;background:var(--border-subtle);border-radius:var(--radius-pill);overflow:hidden;margin-bottom:0.75rem;">
                <div style="width:${Math.min(100, Math.round((cProt / (tProt || 1)) * 100))}%;height:100%;background:#3b82f6;border-radius:var(--radius-pill);"></div>
              </div>
              <div style="display:flex;justify-content:space-between;font-size:0.85rem;color:var(--text-secondary);border-top:1px dashed var(--border-subtle);padding-top:0.5rem;">
                <span>Target: <strong>${tProt} g</strong></span>
                <span>Remaining: <strong style="color:#3b82f6;">${rProt} g</strong></span>
              </div>
            </div>

            <!-- Carbohydrates Card -->
            <div class="section-card" style="padding:1.25rem;border-top:4px solid #f59e0b;">
              <div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:0.5rem;">
                <strong style="font-size:1rem;color:var(--text-secondary);">🌾 Carbohydrates</strong>
                <span class="badge ${cCarb > tCarb * 1.1 ? 'badge-warning' : 'badge-success'}">${Math.round((cCarb / (tCarb || 1)) * 100)}%</span>
              </div>
              <div style="font-size:1.8rem;font-weight:700;margin-bottom:0.5rem;color:var(--text-primary);">
                ${cCarb} <span style="font-size:1rem;font-weight:normal;color:var(--text-muted);">/ ${tCarb} g</span>
              </div>
              <div style="width:100%;height:8px;background:var(--border-subtle);border-radius:var(--radius-pill);overflow:hidden;margin-bottom:0.75rem;">
                <div style="width:${Math.min(100, Math.round((cCarb / (tCarb || 1)) * 100))}%;height:100%;background:#f59e0b;border-radius:var(--radius-pill);"></div>
              </div>
              <div style="display:flex;justify-content:space-between;font-size:0.85rem;color:var(--text-secondary);border-top:1px dashed var(--border-subtle);padding-top:0.5rem;">
                <span>Target: <strong>${tCarb} g</strong></span>
                <span>Remaining: <strong style="color:#f59e0b;">${rCarb} g</strong></span>
              </div>
            </div>

            <!-- Fat Card -->
            <div class="section-card" style="padding:1.25rem;border-top:4px solid #ef4444;">
              <div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:0.5rem;">
                <strong style="font-size:1rem;color:var(--text-secondary);">🥑 Healthy Fats</strong>
                <span class="badge ${cFat > tFat * 1.1 ? 'badge-warning' : 'badge-success'}">${Math.round((cFat / (tFat || 1)) * 100)}%</span>
              </div>
              <div style="font-size:1.8rem;font-weight:700;margin-bottom:0.5rem;color:var(--text-primary);">
                ${cFat} <span style="font-size:1rem;font-weight:normal;color:var(--text-muted);">/ ${tFat} g</span>
              </div>
              <div style="width:100%;height:8px;background:var(--border-subtle);border-radius:var(--radius-pill);overflow:hidden;margin-bottom:0.75rem;">
                <div style="width:${Math.min(100, Math.round((cFat / (tFat || 1)) * 100))}%;height:100%;background:#ef4444;border-radius:var(--radius-pill);"></div>
              </div>
              <div style="display:flex;justify-content:space-between;font-size:0.85rem;color:var(--text-secondary);border-top:1px dashed var(--border-subtle);padding-top:0.5rem;">
                <span>Target: <strong>${tFat} g</strong></span>
                <span>Remaining: <strong style="color:#ef4444;">${rFat} g</strong></span>
              </div>
            </div>
          </div>
        </div>

        <!-- METABOLIC INTELLIGENCE & MICROBIOME SECTION (SERIES-A) -->
        <div style="margin-bottom:1.5rem;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.75rem;flex-wrap:wrap;gap:0.5rem;">
            <h2 style="font-size:1.15rem;margin:0;display:flex;align-items:center;gap:0.5rem;">
              <span>🧬 Precision Metabolic & Gut Health</span>
              <span class="badge badge-success" style="font-size:0.75rem;">Series-A Engine</span>
            </h2>
            <button type="button" id="dashExploreMetabolicBtn" class="btn-link" style="font-size:0.85rem;color:var(--primary);font-weight:600;background:none;border:none;cursor:pointer;">
              Explore Full Metabolic Lab →
            </button>
          </div>

          <div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(320px, 1fr));gap:1rem;">
            <!-- Gut Microbiome Plant Diversity Card -->
            <div class="section-card" style="padding:1.25rem;border-left:4px solid #10b981;">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:0.5rem;">
                <div>
                  <strong style="font-size:0.95rem;color:var(--text-heading);display:flex;align-items:center;gap:6px;">
                    <span>🌱</span> Gut Microbiome Diversity
                  </strong>
                  <span style="font-size:0.75rem;color:var(--text-muted);">30 plant types a week (American Gut Project)</span>
                </div>
                <span class="badge ${!gutAssessed ? 'badge-muted' : gut.unique_plants_count >= 25 ? 'badge-success' : 'badge-warning'}">
                  ${!gutAssessed ? 'Not yet measured' : gut.unique_plants_count >= 30 ? 'Target Met' : `${Math.round(gut.diversity_percentage || 0)}%`}
                </span>
              </div>

              <div style="display:flex;align-items:baseline;gap:8px;margin:0.75rem 0 0.5rem;">
                <span style="font-size:1.8rem;font-weight:800;color:var(--text-primary);">${gutAssessed ? gut.unique_plants_count : '—'}</span>
                <span style="font-size:0.95rem;color:var(--text-muted);">${gutAssessed ? `/ 30 distinct plants (${escapeHtml(gut.source || 'this week')})` : 'Plan or log meals to see your plant variety'}</span>
              </div>

              <div style="width:100%;height:8px;background:var(--border-subtle);border-radius:var(--radius-pill);overflow:hidden;margin-bottom:0.75rem;">
                <div style="width:${gutAssessed ? Math.min(100, Math.round((gut.unique_plants_count / 30) * 100)) : 0}%;height:100%;background:#10b981;border-radius:var(--radius-pill);"></div>
              </div>

              <div style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:0.75rem;">
                ${(Array.isArray(gut.unique_plants) ? gut.unique_plants : Object.values(gut.category_breakdown || {}).flat()).slice(0, 7).map(p => `<span class="plant-pill" style="font-size:0.7rem;padding:2px 8px;border-radius:12px;background:var(--bg-subtle);border:1px solid var(--border-subtle);color:var(--text-secondary);">${escapeHtml(p)}</span>`).join('')}
                ${(Array.isArray(gut.unique_plants) ? gut.unique_plants : Object.values(gut.category_breakdown || {}).flat()).length > 7 ? `<span style="font-size:0.7rem;color:var(--text-muted);align-self:center;">+${(Array.isArray(gut.unique_plants) ? gut.unique_plants : Object.values(gut.category_breakdown || {}).flat()).length - 7} more</span>` : ''}
              </div>

              <p style="font-size:0.775rem;color:var(--text-muted);margin:0;line-height:1.4;">
                💡 <em>Diverse plant fiber produces Short-Chain Fatty Acids (SCFAs), improving gut barrier integrity and insulin sensitivity.</em>
              </p>
            </div>

            <!-- Postprandial Glucose & Food Sequencing Card -->
            <div class="section-card" style="padding:1.25rem;border-left:4px solid #8b5cf6;">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:0.5rem;">
                <div>
                  <strong style="font-size:0.95rem;color:var(--text-heading);display:flex;align-items:center;gap:6px;">
                    <span>📈</span> Postprandial Glycemic Stability
                  </strong>
                  <span style="font-size:0.75rem;color:var(--text-muted);">Pharmacokinetic Glucose Simulator</span>
                </div>
                <span class="badge" style="background:rgba(139,92,246,0.15);color:#8b5cf6;border:1px solid rgba(139,92,246,0.3);">
                  -34% Spike Blunting
                </span>
              </div>

              <div style="margin:0.75rem 0;padding:8px 10px;background:var(--bg-subtle);border-radius:6px;font-size:0.825rem;">
                <div style="font-weight:600;color:var(--text-heading);margin-bottom:4px;">Scientific Meal Sequencing Order:</div>
                <div style="display:flex;gap:6px;font-size:0.775rem;color:var(--text-secondary);flex-wrap:wrap;">
                  <span>1️⃣ <strong>Fiber</strong> (Salad)</span> →
                  <span>2️⃣ <strong>Protein/Fats</strong> (Dal/Paneer)</span> →
                  <span>3️⃣ <strong>Carbs</strong> (Roti/Rice)</span>
                </div>
              </div>

              <p style="font-size:0.775rem;color:var(--text-muted);margin:0 0 0.75rem;line-height:1.4;">
                Consuming fiber & protein before carbs slows gastric emptying and dampens postprandial glucose excursions.
              </p>

              <button type="button" id="dashSimulateCurveBtn" class="btn btn-secondary btn-sm" style="width:100%;font-size:0.8rem;display:flex;align-items:center;justify-content:center;gap:6px;">
                <span>🔬 View 180-Min Glucose Curve Simulator</span>
              </button>
            </div>
          </div>
        </div>

        <!-- 2-COLUMN SECTION: BODY & GOAL vs TODAY'S MEALS -->
        <div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(320px, 1fr));gap:1rem;margin-bottom:1.5rem;">
          <!-- Left: Body & Target Explanation -->
          <div class="section-card" style="padding:1.5rem;">
            <h3 style="font-size:1.1rem;margin:0 0 1rem 0;display:flex;align-items:center;gap:0.5rem;">
              <span>⚖️ Body & Goal Profile</span>
            </h3>

            <div style="display:flex;align-items:center;justify-content:space-between;padding:0.75rem;background:var(--bg-subtle);border-radius:var(--radius-md);margin-bottom:0.75rem;">
              <div>
                <span style="font-size:0.85rem;color:var(--text-secondary);display:block;">Body Mass Index (BMI)</span>
                <strong style="font-size:1.4rem;">${bmi.toFixed(1)}</strong>
              </div>
              <div style="text-align:right;">
                <span class="badge ${bmiCls}" style="font-size:0.85rem;">${bmiCat}</span>
                <small style="display:block;font-size:0.75rem;color:var(--text-muted);margin-top:0.25rem;">Asian-Indian Cutoffs</small>
              </div>
            </div>

            <p style="font-size:0.8rem;color:var(--text-muted);line-height:1.4;margin-bottom:1rem;">
              Using Asian-Indian cut-offs (healthy 18.5–22.9, overweight 23.0–24.9), which are lower than WHO international cutoffs (healthy 18.5–24.9) because cardiometabolic health risk rises at lower BMI levels in South Asian populations.
            </p>

            <div style="display:flex;justify-content:space-between;font-size:0.9rem;padding:0.5rem 0;border-top:1px solid var(--border-subtle);">
              <span style="color:var(--text-secondary);">Current Fitness Goal:</span>
              <strong>${goalLabel}</strong>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:0.9rem;padding:0.5rem 0;border-top:1px solid var(--border-subtle);">
              <span style="color:var(--text-secondary);">Activity Level:</span>
              <strong style="text-transform:capitalize;">${state.healthProfile?.activity_level?.replace('_', ' ') || 'Sedentary'}</strong>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:0.9rem;padding:0.5rem 0;border-top:1px solid var(--border-subtle);">
              <span style="color:var(--text-secondary);">Estimated Maintenance TDEE:</span>
              <strong>${fullNutrientData?.tdee || Math.round(tCal)} kcal</strong>
            </div>
          </div>

          <!-- Right: Today's Meals & Quick Food Log -->
          <div class="section-card" style="padding:1.5rem;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:1rem;">
              <h3 style="font-size:1.1rem;margin:0;display:flex;align-items:center;gap:0.5rem;">
                <span>🍽️ Today's Food Log</span>
              </h3>
              <button type="button" id="dashLogMealBtn" class="btn btn-secondary btn-sm">
                + Log Food
              </button>
            </div>

            <div style="display:flex;flex-direction:column;gap:0.75rem;">
              ${renderMealSlotRow('Breakfast', '🌅', todayLogs.find((l) => l.meal_type === 'breakfast'))}
              ${renderMealSlotRow('Lunch', '☀️', todayLogs.find((l) => l.meal_type === 'lunch'))}
              ${renderMealSlotRow('Evening Snacks', '☕', todayLogs.find((l) => l.meal_type?.includes('snack')))}
              ${renderMealSlotRow('Dinner', '🌙', todayLogs.find((l) => l.meal_type === 'dinner'))}
            </div>

            <div style="margin-top:1rem;padding-top:0.75rem;border-top:1px solid var(--border-subtle);display:flex;justify-content:space-between;align-items:center;">
              <span style="font-size:0.85rem;color:var(--text-muted);">Want a structured 7-day Indian meal plan?</span>
              <button type="button" id="dashViewPlanBtn" class="btn-link" style="font-size:0.85rem;color:var(--primary);font-weight:600;background:none;border:none;cursor:pointer;">
                View Meal Plan →
              </button>
            </div>
          </div>
        </div>

        <!-- AI NUTRITION COACH ASSISTANT BANNER -->
        <div class="section-card" style="padding:1.5rem;background:var(--bg-subtle);border:1px solid var(--border-subtle);margin-bottom:1.5rem;">
          <div style="display:flex;align-items:center;gap:0.75rem;margin-bottom:0.75rem;">
            <div style="font-size:1.8rem;">🤖</div>
            <div>
              <h3 style="margin:0;font-size:1.1rem;">AI Nutrition Coach</h3>
              <p style="margin:0;font-size:0.85rem;color:var(--text-secondary);">
                Trained on ICMR-NIN 2024 guidelines. Ask any question personalized to your numbers.
              </p>
            </div>
          </div>

          <p style="font-size:0.85rem;color:var(--text-muted);margin-bottom:0.75rem;">Suggested questions for you right now:</p>
          <div style="display:flex;gap:0.5rem;flex-wrap:wrap;margin-bottom:1rem;">
            <button type="button" class="suggest-chip dash-prompt-chip" data-prompt="Why is my current calorie target set to ${tCal} kcal?">
              "Why is my calorie target ${tCal} kcal?"
            </button>
            <button type="button" class="suggest-chip dash-prompt-chip" data-prompt="What should I eat for dinner to reach my remaining ${rProt}g protein?">
              "How do I reach my remaining ${rProt}g protein?"
            </button>
            <button type="button" class="suggest-chip dash-prompt-chip" data-prompt="Can I replace white rice with roti, and what is the portion difference?">
              "Can I replace rice with roti?"
            </button>
            <button type="button" class="suggest-chip dash-prompt-chip" data-prompt="Suggest high-protein Indian breakfast options under 400 calories.">
              "Suggest high-protein Indian breakfasts"
            </button>
          </div>

          <button type="button" id="dashStartChatBtn" class="btn btn-primary" style="display:inline-flex;align-items:center;gap:0.5rem;">
            <span>Open AI Nutrition Coach</span>
            <span>→</span>
          </button>
        </div>

        <!-- Medical Disclaimer -->
        <p style="text-align:center;font-size:0.8rem;color:var(--text-muted);margin:1.5rem 0 0.5rem 0;">
          ⚕️ Nutrition targets and guidance are scientific estimates based on ICMR-NIN & WHO formulas. They are for educational & lifestyle guidance and do not replace registered clinical care.
        </p>
      `;

      loadingDiv.style.display = 'none';
      contentDiv.style.display = 'block';

      // Navigation listeners
      contentDiv.querySelector('#dashLogMealBtn')?.addEventListener('click', () => nav(7));
      contentDiv.querySelector('#dashViewPlanBtn')?.addEventListener('click', () => nav(4));
      contentDiv.querySelector('#dashStartChatBtn')?.addEventListener('click', () => nav(6));
      contentDiv.querySelector('#dashExploreMetabolicBtn')?.addEventListener('click', () => nav(12));
      contentDiv.querySelector('#dashSimulateCurveBtn')?.addEventListener('click', () => nav(12));

      // Quick prompt chip clicks
      contentDiv.querySelectorAll('.dash-prompt-chip').forEach((chip) => {
        chip.addEventListener('click', () => {
          const query = chip.getAttribute('data-prompt');
          state._prefilledChat = query;
          nav(6);
        });
      });

    } catch (err) {
      console.error('Failed to render dashboard data:', err);
      root.querySelector('#dashLoading').innerHTML = `
        <div class="alert alert-danger">
          Could not load dashboard: ${err.message}. Please check your connection and try refreshing.
        </div>
      `;
    }
  }

  function renderMealSlotRow(title, icon, log) {
    const isLogged = Boolean(log);
    return `
      <div style="display:flex;align-items:center;justify-content:space-between;padding:0.6rem 0.75rem;border-radius:var(--radius-sm);background:var(--bg-card);border:1px solid var(--border-subtle);">
        <div style="display:flex;align-items:center;gap:0.5rem;">
          <span>${icon}</span>
          <span style="font-size:0.9rem;font-weight:600;">${title}</span>
        </div>
        <div>
          ${isLogged ? `
            <span class="badge badge-success" style="font-size:0.75rem;">✓ ${escapeHtml(log.meal_name || 'Logged')}</span>
          ` : `
            <span class="badge badge-muted" style="font-size:0.75rem;">Pending</span>
          `}
        </div>
      </div>
    `;
  }

  function formatGoalLabel(goal) {
    if (goal === 'lose_weight') return 'Weight Loss (Calorie Deficit)';
    if (goal === 'gain_muscle') return 'Muscle Building (High Protein)';
    if (goal === 'gain_weight') return 'Weight Gain (Calorie Surplus)';
    return 'Weight Maintenance';
  }
}

/* ── Photo meal logging: analyse, review, then log ──────────────────────── */
//
// Rewritten in the October 2026 audit. The old modal read field names the
// backend never sent (estimated_protein_g...), so every photo logged a fixed
// 17 g protein / 76 g carbs / 15 g fat; it logged those fallbacks even when
// the upload failed; and a "Use Sample Indian Thali" button wrote invented
// numbers into the real account. Now the server lists the items it sees, the
// user corrects portions, and the server recomputes nutrition from IFCT 2017
// for exactly what was confirmed.

/** Downscale a photo in the browser before upload: 5 MB phone photos over 3G are slow. */
async function compressImage(file, maxSide = 1600, quality = 0.85) {
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
    return blob ? new File([blob], 'meal.jpg', { type: 'image/jpeg' }) : file;
  } catch {
    return file;
  }
}

function openSnapLogModal(nav, onRefresh) {
  const existing = document.getElementById('snapLogModal');
  if (existing) existing.remove();

  const backdrop = document.createElement('div');
  backdrop.id = 'snapLogModal';
  backdrop.className = 'modal-backdrop';
  backdrop.innerHTML = `
    <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="snapTitle" style="max-width:560px;width:95%;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
        <h3 id="snapTitle" style="margin:0;font-size:1.2rem;display:flex;align-items:center;gap:8px;">
          <span aria-hidden="true">📸</span> Log a meal from a photo
        </h3>
        <button type="button" id="closeSnapModal" aria-label="Close" style="background:none;border:none;font-size:1.4rem;color:var(--text-muted);cursor:pointer;line-height:1;">&times;</button>
      </div>
      <p style="font-size:0.85rem;color:var(--text-muted);margin:0 0 14px;line-height:1.4;">
        We identify the foods and estimate portions. You check them, then we calculate
        nutrition from the Indian Food Composition Tables (IFCT 2017). Photo estimates are rough.
      </p>

      <label class="btn btn-secondary btn-sm" style="cursor:pointer;display:inline-flex;align-items:center;gap:6px;margin-bottom:14px;">
        <span>📷 Take or choose a photo</span>
        <input type="file" id="snapFileInput" accept="image/*" capture="environment" style="display:none;" />
      </label>

      <div id="snapPreviewBox" style="display:none;margin-bottom:14px;text-align:center;">
        <img id="snapPreviewImg" alt="Your meal" style="max-height:160px;max-width:100%;border-radius:8px;border:1px solid var(--border-subtle);object-fit:cover;" />
      </div>

      <div id="snapResultArea" style="display:none;margin-bottom:14px;padding:12px;background:var(--bg-subtle);border-radius:8px;border:1px solid var(--border-subtle);"></div>

      <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:10px;border-top:1px solid var(--border-subtle);">
        <button type="button" id="snapCancelBtn" class="btn btn-secondary btn-sm">Cancel</button>
        <button type="button" id="snapAnalyzeBtn" class="btn btn-primary btn-sm" disabled>Identify foods</button>
      </div>
    </div>
  `;

  document.body.appendChild(backdrop);
  const close = () => {
    document.removeEventListener('keydown', onKey);
    backdrop.remove();
  };
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  document.addEventListener('keydown', onKey);
  backdrop.querySelector('#closeSnapModal').addEventListener('click', close);
  backdrop.querySelector('#snapCancelBtn').addEventListener('click', close);
  backdrop.addEventListener('click', (e) => { if (e.target === backdrop) close(); });

  const fileInput = backdrop.querySelector('#snapFileInput');
  const previewBox = backdrop.querySelector('#snapPreviewBox');
  const previewImg = backdrop.querySelector('#snapPreviewImg');
  const resultArea = backdrop.querySelector('#snapResultArea');
  const analyzeBtn = backdrop.querySelector('#snapAnalyzeBtn');
  let selectedFile = null;

  fileInput.addEventListener('change', (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    selectedFile = file;
    previewImg.src = URL.createObjectURL(file);
    previewBox.style.display = 'block';
    analyzeBtn.disabled = false;
    resultArea.style.display = 'none';
  });

  analyzeBtn.addEventListener('click', async () => {
    if (!selectedFile) return;
    analyzeBtn.disabled = true;
    analyzeBtn.textContent = 'Identifying…';
    const upload = await compressImage(selectedFile);
    const analysis = await postFileWithData('/api/chat-image', upload, 'file', {});
    analyzeBtn.textContent = 'Identify foods';

    resultArea.style.display = 'block';
    // A failed upload returns null. Nothing is logged in that case -- the old
    // modal logged its fallback numbers anyway.
    if (!analysis) {
      resultArea.innerHTML = '<p class="text-muted" style="margin:0;">The photo could not be analysed. Nothing was logged.</p>';
      analyzeBtn.disabled = false;
      return;
    }
    if (!analysis.recognised) {
      resultArea.innerHTML = `<p style="margin:0;">${escapeHtml(analysis.reason || 'No food was recognised.')} Nothing was logged.</p>`;
      analyzeBtn.disabled = false;
      return;
    }
    renderReview(analysis);
  });

  function renderReview(analysis) {
    const items = analysis.items.map((item) => ({ ...item }));
    const n = analysis.nutrition || {};
    const confidence = Number.isFinite(analysis.confidence_score)
      ? `${Math.round(analysis.confidence_score * 100)}%` : 'not given';
    resultArea.innerHTML = `
      <div style="font-weight:700;margin-bottom:4px;">🍽️ ${escapeHtml(analysis.dish_name || 'Your meal')}</div>
      <div style="font-size:0.75rem;color:var(--text-muted);margin-bottom:8px;">
        Recognition confidence (lowest item): ${escapeHtml(confidence)}
      </div>
      <table class="data-table" style="width:100%;font-size:0.85rem;">
        <thead><tr><th>Food</th><th>Portion (cooked g)</th><th></th></tr></thead>
        <tbody id="snapItems"></tbody>
      </table>
      ${(analysis.unresolved || []).length ? `<p style="font-size:0.75rem;color:var(--text-muted);">
        Not in the food database, so not counted: ${analysis.unresolved.map(escapeHtml).join(', ')}</p>` : ''}
      <p style="font-size:0.85rem;margin:10px 0 4px;">
        As identified: <strong>${Math.round(n.calories || 0)} kcal</strong> ·
        protein ${Math.round(n.protein_g || 0)} g · carbs ${Math.round(n.carbs_g || 0)} g · fat ${Math.round(n.fat_g || 0)} g
      </p>
      <p style="font-size:0.75rem;color:var(--text-muted);margin:0 0 10px;">${escapeHtml(analysis.estimate_note || '')}
        If you change portions, the totals are recalculated when you log.</p>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;">
        <label for="snapMealSlotSelect" style="font-size:0.85rem;">Meal</label>
        <select id="snapMealSlotSelect" class="form-select form-select-sm" style="width:auto;">
          <option value="breakfast">Breakfast</option>
          <option value="lunch" selected>Lunch</option>
          <option value="evening_snack">Evening snack</option>
          <option value="dinner">Dinner</option>
        </select>
      </div>
      <button type="button" id="confirmLogPlateBtn" class="btn btn-primary btn-sm" style="width:100%;font-weight:600;">
        ✓ These are right — log this meal
      </button>
    `;
    const tbody = resultArea.querySelector('#snapItems');
    const drawRows = () => {
      tbody.innerHTML = items.map((item, i) => `
        <tr>
          <td>${escapeHtml(item.name)}${item.household_measure ? `<div style="font-size:0.7rem;color:var(--text-muted);">${escapeHtml(item.household_measure)}</div>` : ''}</td>
          <td><input type="number" inputmode="numeric" min="1" max="2000" step="5" value="${Number(item.cooked_grams) || 0}"
                     data-i="${i}" aria-label="Portion of ${escapeHtml(item.name)} in grams" style="width:90px;" /></td>
          <td><button type="button" class="btn btn-secondary btn-sm" data-remove="${i}" aria-label="Remove ${escapeHtml(item.name)}">✕</button></td>
        </tr>`).join('');
    };
    drawRows();
    tbody.addEventListener('input', (e) => {
      const i = Number(e.target.dataset.i);
      if (Number.isInteger(i)) items[i].cooked_grams = Number(e.target.value);
    });
    tbody.addEventListener('click', (e) => {
      const i = Number(e.target.dataset.remove);
      if (Number.isInteger(i)) { items.splice(i, 1); drawRows(); }
    });

    resultArea.querySelector('#confirmLogPlateBtn').addEventListener('click', async (e) => {
      const confirmBtn = e.currentTarget;
      const kept = items.filter((item) => Number(item.cooked_grams) > 0);
      if (!kept.length) { toast.info('Add at least one food with a portion.'); return; }
      confirmBtn.disabled = true;
      confirmBtn.textContent = 'Logging…';
      const logRes = await postJSON('/api/chat-image/log-confirmed', {
        user_id: state.userId,
        dish_name: analysis.dish_name || 'Meal from photo',
        meal_type: resultArea.querySelector('#snapMealSlotSelect').value,
        items: kept.map((item) => ({
          name: item.name, cooked_grams: Number(item.cooked_grams),
          main_ingredient: item.matched_food || null,
        })),
      });
      // Success only on a confirmed save.
      if (logRes && logRes.status === 'success') {
        toast.success(`Logged ${Math.round(logRes.item.calories)} kcal, ${Math.round(logRes.item.protein_g)} g protein.`);
        close();
        if (typeof onRefresh === 'function') onRefresh();
      } else {
        confirmBtn.disabled = false;
        confirmBtn.textContent = '✓ These are right — log this meal';
      }
    });
  }
}

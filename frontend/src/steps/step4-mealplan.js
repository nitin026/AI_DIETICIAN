// src/steps/step4-mealplan.js
import { runJob, postJSON, escapeHtml, toast } from '../api.js';
import { state } from '../state.js';
import { goToStep, renderWizardStepper } from '../main.js';
import { t, getUILanguage } from '../i18n.js';
import {
  showSkeleton, emptyState, errorState, busyButton,
  inr, minutes, sectionHeader, progressBar, todayIST,
} from '../ui.js';

const MEAL_SLOTS = [
  { key: 'breakfast',          icon: '🌅', labelKey: 'meal.breakfast' },
  { key: 'mid_morning_snack',  icon: '🍵', labelKey: 'meal.midMorning' },
  { key: 'lunch',              icon: '🍛', labelKey: 'meal.lunch' },
  { key: 'evening_snack',      icon: '☕', labelKey: 'meal.eveningSnack' },
  { key: 'dinner',             icon: '🌙', labelKey: 'meal.dinner' },
];

const DAY_NAMES = {
  en: ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'],
  hi: ['सोमवार', 'मंगलवार', 'बुधवार', 'गुरुवार', 'शुक्रवार', 'शनिवार', 'रविवार'],
};

export function renderMealPlan(root) {
  renderWizardStepper(root, 4);

  const wrap = document.createElement('div');
  wrap.innerHTML = `
    <h2 class="step-header">🍽️ ${escapeHtml(t('meal.title'))}</h2>
    <p class="step-description">${escapeHtml(t('meal.description'))}</p>
    <div id="mealBody"></div>
  `;
  root.appendChild(wrap);

  const body = wrap.querySelector('#mealBody');

  if (state.mealPlanResponse) {
    display(state.mealPlanResponse);
  } else {
    body.innerHTML = `<div class="section-card">${emptyState({
      icon: '🍽️',
      title: t('meal.empty'),
      body: t('meal.emptyBody'),
      actionLabel: t('meal.generate'),
      actionId: 'genMealBtn',
    })}</div>`;
    body.querySelector('#genMealBtn').addEventListener('click', load);
  }

  /* ── Load ────────────────────────────────────────────────────────── */

  async function load() {
    // A skeleton in the shape of the week, plus an honest time estimate.
    // A one-minute wait with no indication of progress is where users leave.
    body.innerHTML = `
      <div class="section-card">
        <div class="loading-headline">
          <span class="spinner"></span>
          <div>
            <strong>${escapeHtml(t('meal.generating'))}</strong>
            <span class="field-help">${escapeHtml(t('meal.generatingHint'))}</span>
          </div>
        </div>
        <div id="mealProgress" style="margin-top:0.9rem;"></div>
      </div>
      ${'<div class="section-card">' + '<div class="sk sk-card"><div class="sk-line w40"></div><div class="sk-line w90"></div><div class="sk-line w70"></div></div>'.repeat(2) + '</div>'}
    `;

    const progressEl = body.querySelector('#mealProgress');
    let pct = 4;
    const tick = setInterval(() => {
      // Creeps toward 90 and stops: never show 100% before the data is here.
      pct = Math.min(90, pct + Math.random() * 6);
      progressEl.innerHTML = progressBar(pct, t('meal.generating'));
    }, 900);
    progressEl.innerHTML = progressBar(pct, t('meal.generating'));

    try {
      const resp = await runJob('/generate-meal-plan/async', {
        user_id: state.userId,
        health_profile: state.healthProfile,
        preference_profile: state.preferenceProfile,
        // Must be `daily_targets`: the API ignores any other key and silently
        // recomputes the whole nutrient analysis, costing an extra LLM call and
        // a RAG pass on every meal plan.
        daily_targets: state.nutrientResponse?.daily_targets || null,
      }, { userId: state.userId });

      clearInterval(tick);
      state.mealPlanResponse = resp;
      state.mealPlanAttempted = true;
      display(resp);
    } catch (err) {
      clearInterval(tick);
      errorState(body, err, load);
    }
  }

  /* ── Display ─────────────────────────────────────────────────────── */

  function display(resp) {
    const week = resp.week || resp.days || [];
    if (!week.length) {
      body.innerHTML = `<div class="section-card">${emptyState({
        icon: '🍽️', title: t('meal.empty'), body: t('meal.emptyBody'),
        actionLabel: t('common.regenerate'), actionId: 'genMealBtn',
      })}</div>`;
      body.querySelector('#genMealBtn').addEventListener('click', load);
      return;
    }

    const lang = getUILanguage();
    const names = DAY_NAMES[lang] || DAY_NAMES.en;
    const targetKcal = Number(state.nutrientResponse?.daily_targets?.calories) || 0;

    // A week that fell back to the standard template used to be indistinguishable
    // from a personalised one. Say so plainly, and mark the affected tabs.
    const degradedBanner = resp.degraded
      ? `<div class="alert alert-warning" role="status" style="margin-bottom:1rem;">
           <strong>⚠️ Partly standard plan.</strong>
           ${escapeHtml(resp.degraded_reason || 'Some days could not be personalised.')}
           These days are not tailored to your profile — regenerate later for a personalised week.
         </div>`
      : '';

    body.innerHTML = `
      ${degradedBanner}
      <div class="section-card">
        ${sectionHeader('📅', t('meal.title'),
          `<button class="btn btn-secondary btn-sm" id="regenBtn">🔄 ${escapeHtml(t('common.regenerate'))}</button>`)}
        <div class="day-tabs" role="tablist" aria-label="${escapeHtml(t('meal.title'))}">
          ${week.map((d, i) => `
            <button role="tab" class="day-tab${i === 0 ? ' active' : ''}"
                    aria-selected="${i === 0}" data-day="${i}">
              <span class="day-tab-num">${i + 1}</span>
              <span class="day-tab-name">${escapeHtml(d.day || names[i % 7])}${d.source === 'template' ? ' *' : ''}</span>
            </button>`).join('')}
        </div>
      </div>
      <div id="dayPanel"></div>
      <div class="btn-group" style="margin-top:1rem;">
        <button class="btn btn-secondary" id="backToNutrients">← ${escapeHtml(t('common.back'))}</button>
        <button class="btn btn-primary" id="toGrocery">${escapeHtml(t('nav.grocery'))} →</button>
      </div>
    `;

    const panel = body.querySelector('#dayPanel');
    const tabs = [...body.querySelectorAll('.day-tab')];

    tabs.forEach((tab) => tab.addEventListener('click', () => {
      tabs.forEach((x) => {
        x.classList.toggle('active', x === tab);
        x.setAttribute('aria-selected', x === tab ? 'true' : 'false');
      });
      renderDay(week[Number(tab.dataset.day)]);
      // Keep the chosen day visible when the tab strip scrolls horizontally.
      tab.scrollIntoView({ inline: 'nearest', block: 'nearest', behavior: 'smooth' });
    }));

    body.querySelector('#regenBtn').addEventListener('click', () => {
      state.mealPlanResponse = null;
      load();
    });
    body.querySelector('#backToNutrients').addEventListener('click', () => goToStep(3));
    body.querySelector('#toGrocery').addEventListener('click', () => goToStep(5));

    renderDay(week[0]);

    /* ── One day ───────────────────────────────────────────────────── */

    function renderDay(day) {
      if (!day) { panel.innerHTML = ''; return; }

      const meals = day.meals || day;
      const totals = day.daily_totals || day.totals || {};
      const dayKcal = Number(totals.calories) || sumMealField(meals, 'calories');

      const pctOfTarget = targetKcal ? Math.round((dayKcal / targetKcal) * 100) : 0;
      const kcalTone = !targetKcal ? 'badge-muted'
        : Math.abs(pctOfTarget - 100) <= 10 ? 'badge-success'
        : Math.abs(pctOfTarget - 100) <= 20 ? 'badge-warning' : 'badge-danger';

      panel.innerHTML = `
        <div class="section-card day-summary">
          <div class="metrics-row">
            ${metric(Math.round(dayKcal), 'kcal', t('meal.dayTotal'),
              targetKcal ? `<span class="badge ${kcalTone}">${pctOfTarget}% ${t('meal.vsTarget')}</span>` : '')}
            ${metric(round1(totals.protein_g ?? sumMealField(meals, 'protein_g')), 'g', t('nutrients.protein'))}
            ${metric(round1(totals.carbs_g ?? sumMealField(meals, 'carbs_g')), 'g', t('nutrients.carbs'))}
            ${metric(round1(totals.fat_g ?? sumMealField(meals, 'fat_g')), 'g', t('nutrients.fat'))}
          </div>
        </div>
        ${MEAL_SLOTS.map((slot) => mealCard(slot, meals[slot.key], day)).join('')}
      `;

      panel.querySelectorAll('.expandable-header').forEach((h) =>
        h.addEventListener('click', () => h.parentElement.classList.toggle('open')));

      panel.querySelectorAll('[data-feedback]').forEach((btn) =>
        btn.addEventListener('click', () => sendFeedback(btn)));

      // Recipe steps are fetched for one dish when the reader asks. The plan
      // ships none, because generating 35 recipes up front costs more tokens
      // than everything else in the plan and the provider budget is what
      // decides whether a plan gets generated at all.
      panel.querySelectorAll('.recipe-btn').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const slotKey = btn.dataset.slot;
          const mealObj = meals[slotKey];
          const host = panel.querySelector(`.recipe-host[data-slot="${slotKey}"]`);
          if (!mealObj || !host) return;

          const done = busyButton(btn, t('meal.loadingMethod'));
          try {
            const resp = await postJSON('/generate-meal-plan/recipe', {
              dish_name: mealObj.name,
              ingredients: mealObj.ingredients || [],
              portions_g: mealObj.portions_g || {},
              cooking_skill: state.preferenceProfile?.cooking_skill || 'intermediate',
              regional_cuisine: state.preferenceProfile?.regional_cuisine || 'pan_indian',
            });
            if (resp && resp.available && resp.steps.length) {
              mealObj.recipe_steps = resp.steps;
              host.innerHTML = `
                <div class="expandable open">
                  <div class="expandable-header" role="button" tabindex="0">
                    <span>👩‍🍳 ${escapeHtml(t('meal.method'))}</span><span>▼</span>
                  </div>
                  <div class="expandable-body">
                    <ol class="recipe-steps">${resp.steps.map((step) =>
                      `<li>${escapeHtml(step)}</li>`).join('')}</ol>
                  </div>
                </div>`;
              host.querySelector('.expandable-header').addEventListener('click', (e) =>
                e.currentTarget.parentElement.classList.toggle('open'));
              btn.remove();
            } else {
              // `toast` is an object; calling it threw a TypeError here.
              toast.warning(resp?.reason || t('meal.methodUnavailable'));
            }
          } finally {
            done();
          }
        });
      });

      panel.querySelectorAll('.swap-dish-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          const slotKey = btn.dataset.slot;
          const slotObj = MEAL_SLOTS.find((s) => s.key === slotKey) || { key: slotKey, labelKey: slotKey };
          const mealObj = meals[slotKey];
          if (mealObj) {
            openSwapModal(slotObj, mealObj, day, () => renderDay(day));
          }
        });
      });
    }
  }

  /* ── Pieces ──────────────────────────────────────────────────────── */

  function mealCard(slot, meal, day) {
    if (!meal) return '';

    // A slot the backend could not fill without breaking one of the user's
    // allergy or dislike exclusions. Render it as an empty slot with the
    // reason — never as food, and never with a swap or feedback control.
    if (meal.unavailable) {
      return `
        <div class="section-card meal-card meal-card-unavailable">
          <div class="expandable-header" style="cursor:default;">
            <div>
              <div class="meal-slot-label">${escapeHtml(t(slot.labelKey))}</div>
              <div class="meal-name">${escapeHtml(meal.name || 'No safe option available')}</div>
            </div>
            <span class="badge badge-warning">Not planned</span>
          </div>
          <div class="alert alert-warning" style="margin:0.75rem 0 0;">
            ${escapeHtml(meal.unavailable_reason || 'No dish for this slot fits your listed allergies and dislikes.')}
          </div>
        </div>`;
    }
    const name = meal.name || meal.dish || '—';
    const ingredients = meal.ingredients || [];
    const steps = meal.recipe_steps || meal.steps || [];

    return `
      <div class="section-card meal-card">
        <div class="meal-head">
          <div class="meal-title">
            <span class="meal-icon" aria-hidden="true">${slot.icon}</span>
            <div>
              <span class="meal-slot">${escapeHtml(t(slot.labelKey))}</span>
              <h4 class="meal-name">${escapeHtml(name)}</h4>
            </div>
          </div>
          <div class="meal-meta">
            ${meal.preparation_time_minutes ? `<span class="meal-chip">⏱️ ${escapeHtml(minutes(meal.preparation_time_minutes))}</span>` : ''}
            ${meal.estimated_cost_inr ? `<span class="meal-chip">💰 ${escapeHtml(inr(meal.estimated_cost_inr))}</span>` : ''}
            ${meal.difficulty ? `<span class="badge badge-muted">${escapeHtml(meal.difficulty)}</span>` : ''}
          </div>
        </div>

        ${meal.nutrition_confidence === 'unavailable' ? `
          <div class="alert alert-warning" style="margin:0.5rem 0;font-size:0.8rem;">
            Nutrition not calculated — we could not match these ingredients to the
            food composition table. Treat the portions as a guide only.
          </div>
        ` : `
          <div class="macro-strip">
            ${macroPill(meal.calories, 'kcal')}
            ${macroPill(meal.protein_g, 'g', t('nutrients.protein'))}
            ${macroPill(meal.carbs_g, 'g', t('nutrients.carbs'))}
            ${macroPill(meal.fat_g, 'g', t('nutrients.fat'))}
          </div>
          ${meal.nutrition_confidence === 'estimated' ? `
            <div class="meal-note" style="font-size:0.72rem;opacity:0.75;margin-top:2px;">
              Estimated — ${escapeHtml((meal.unresolved_ingredients || []).join(', '))}
              ${(meal.unresolved_ingredients || []).length === 1 ? 'is' : 'are'} not in the
              composition table, so ${(meal.unresolved_ingredients || []).length === 1 ? 'its' : 'their'}
              contribution is not counted.
            </div>` : ''}
        `}

        ${(slot.key === 'lunch' || slot.key === 'dinner') ? `
          <div style="margin:8px 0;padding:5px 10px;background:rgba(16,185,129,0.08);border-radius:6px;border:1px solid rgba(16,185,129,0.2);font-size:0.775rem;color:#059669;display:flex;align-items:center;gap:6px;">
            <span>🥗</span>
            <span><strong>Eating order:</strong> salad or sabzi first, then dal or protein, then roti or rice. In a small study of people with type 2 diabetes this lowered post-meal glucose peaks (Shukla et al., Diabetes Care 2015); your own response may differ.</span>
          </div>
        ` : ''}

        ${(meal.substitutions || []).length ? `
          <div class="meal-note">
            <strong>${escapeHtml(t('meal.substituted'))}</strong>
            ${meal.substitutions.map((sub) =>
              `<span>${escapeHtml(`${sub.original} → ${sub.substitute}`)}</span>`).join('')}
          </div>` : ''}

        ${ingredients.length ? `
          <div class="meal-section">
            <strong class="meal-section-label">${escapeHtml(t('meal.ingredients'))}</strong>
            <div class="chip-row">${ingredients.map((i) => {
              const grams = meal.portions_g ? meal.portions_g[i] : null;
              // Dry/raw grams, which is how the grocery list and prices work.
              const qty = grams ? ` · ${Math.round(grams)} g` : '';
              return `<span class="chip chip-soft">${escapeHtml(i)}${escapeHtml(qty)}</span>`;
            }).join('')}</div>
          </div>` : ''}

        <div class="recipe-host" data-slot="${slot.key}">
          ${steps.length ? `
            <div class="expandable">
              <div class="expandable-header" role="button" tabindex="0">
                <span>👩‍🍳 ${escapeHtml(t('meal.method'))}</span><span>▼</span>
              </div>
              <div class="expandable-body">
                <ol class="recipe-steps">${steps.map((s) =>
                  `<li>${escapeHtml(s)}</li>`).join('')}</ol>
              </div>
            </div>` : ''}
        </div>

        <div class="meal-actions">
          <button type="button" class="btn btn-secondary btn-sm swap-dish-btn" data-slot="${slot.key}">
            🔄 Swap Dish
          </button>
          ${steps.length ? '' : `
            <button type="button" class="btn btn-secondary btn-sm recipe-btn" data-slot="${slot.key}">
              👩‍🍳 ${escapeHtml(t('meal.showMethod'))}
            </button>`}
          ${meal.youtube_url ? `<a class="btn btn-secondary btn-sm" target="_blank" rel="noopener"
              href="${escapeHtml(meal.youtube_url)}">🎥 ${escapeHtml(t('meal.video'))}</a>` : ''}
          <span class="feedback-label">${escapeHtml(t('meal.feedback'))}</span>
          <button class="icon-btn btn-sm" data-feedback="5" data-slot="${slot.key}"
                  data-meal="${escapeHtml(name)}" data-day="${escapeHtml(day.day || '')}"
                  aria-label="Liked it">👍</button>
          <button class="icon-btn btn-sm" data-feedback="2" data-slot="${slot.key}"
                  data-meal="${escapeHtml(name)}" data-day="${escapeHtml(day.day || '')}"
                  aria-label="Did not like it">👎</button>
        </div>
      </div>`;
  }

  async function sendFeedback(btn) {
    const restore = busyButton(btn, '');
    try {
      // `date` and `meal_type` are required by the API; without them every
      // rating was rejected (422) while the UI said "feedback sent".
      const saved = await postJSON('/feedback', {
        user_id: state.userId,
        date: todayIST(),
        meal_type: btn.dataset.slot || 'lunch',
        meal_name: btn.dataset.meal,
        day: btn.dataset.day,
        rating: Number(btn.dataset.feedback),
        liked: Number(btn.dataset.feedback) >= 4,
      }, { userId: state.userId });
      if (!saved) return;
      toast.success(t('meal.feedbackSent'));
      // Lock the pair so a rating can't be double-sent by an impatient tap.
      btn.closest('.meal-actions').querySelectorAll('[data-feedback]')
        .forEach((b) => { b.disabled = true; });
      btn.classList.add('feedback-chosen');
    } catch (err) {
      toast.error(err.message);
    } finally {
      restore();
      if (btn.classList.contains('feedback-chosen')) btn.disabled = true;
    }
  }

  function metric(value, unit, label, extra = '') {
    return `<div class="metric-card">
      <div class="metric-value">${escapeHtml(String(value ?? '—'))}<span class="metric-unit">${escapeHtml(unit)}</span></div>
      <div class="metric-label">${escapeHtml(label)} ${extra}</div>
    </div>`;
  }

  function macroPill(value, unit, label = '') {
    if (value === undefined || value === null) return '';
    return `<span class="macro-pill">
      <strong>${escapeHtml(String(round1(value)))}${escapeHtml(unit)}</strong>
      ${label ? `<span>${escapeHtml(label)}</span>` : ''}
    </span>`;
  }

  function sumMealField(meals, field) {
    return MEAL_SLOTS.reduce((acc, s) => acc + (Number(meals?.[s.key]?.[field]) || 0), 0);
  }

  function round1(v) {
    const n = Number(v);
    return Number.isFinite(n) ? Math.round(n * 10) / 10 : '—';
  }
}

/* ── Instant Meal Swap Modal ─────────────────────────────────────────── */

async function openSwapModal(slot, meal, day, onSwapCompleted) {
  const existing = document.getElementById('swapMealModal');
  if (existing) existing.remove();

  const backdrop = document.createElement('div');
  backdrop.id = 'swapMealModal';
  backdrop.className = 'modal-backdrop';
  backdrop.innerHTML = `
    <div class="modal-card" style="max-width:600px;width:95%;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <h3 style="margin:0;font-size:1.15rem;display:flex;align-items:center;gap:6px;">
          <span>🔄</span> Swap Dish: <span style="color:var(--primary);">${escapeHtml(meal.name || meal.dish || '')}</span>
        </h3>
        <button type="button" id="closeSwapModal" style="background:none;border:none;font-size:1.4rem;color:var(--text-muted);cursor:pointer;line-height:1;">&times;</button>
      </div>
      <p style="font-size:0.825rem;color:var(--text-muted);margin:0 0 14px;">
        Select an authentic macro-equivalent alternative calibrated to your ${escapeHtml((slot.key || '').replace(/_/g, ' '))} calorie and protein targets:
      </p>

      <div id="swapAlternativesList" style="display:flex;flex-direction:column;gap:10px;margin-bottom:14px;">
        <div style="text-align:center;padding:24px;color:var(--text-muted);">Finding chef & clinical alternatives…</div>
      </div>

      <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:10px;border-top:1px solid var(--border-subtle);">
        <button type="button" id="cancelSwapBtn" class="btn btn-secondary btn-sm">Cancel</button>
      </div>
    </div>
  `;

  document.body.appendChild(backdrop);
  const close = () => backdrop.remove();
  backdrop.querySelector('#closeSwapModal').addEventListener('click', close);
  backdrop.querySelector('#cancelSwapBtn').addEventListener('click', close);
  backdrop.addEventListener('click', (e) => { if (e.target === backdrop) close(); });

  const listContainer = backdrop.querySelector('#swapAlternativesList');

  try {
    // Field names match SwapMealRequest. The old `day`/`slot`/`diet_type`
    // were dropped by the backend, so every swap was a 450 kcal vegetarian
    // lunch. Allergies and conditions are read from the saved profile on the
    // server, not sent from here.
    const res = await postJSON('/generate-meal-plan/swap-meal', {
      user_id: state.userId,
      day_name: day.day || 'Monday',
      meal_slot: slot.key,
      current_dish_name: meal.name || meal.dish || '',
      target_calories: Number(meal.calories) > 0 ? Number(meal.calories) : 400,
      dietary_preference: state.preferenceProfile?.dietary_preference || 'vegetarian',
      regional_cuisine: state.preferenceProfile?.regional_cuisine || 'pan_indian',
    });

    const alternatives = res?.alternatives || [];
    if (!alternatives.length) {
      listContainer.innerHTML = '<p class="text-muted" style="text-align:center;">No direct alternatives found for this slot.</p>';
      return;
    }

    listContainer.innerHTML = '';
    alternatives.forEach((alt) => {
      const card = document.createElement('div');
      card.className = 'swap-card';
      card.style.cssText = 'border:1px solid var(--border-subtle);border-radius:8px;padding:12px;background:var(--bg-subtle);display:flex;justify-content:space-between;align-items:center;gap:12px;transition:all 0.2s ease;';
      const dishTitle = alt.name || alt.dish_name || 'Alternative Dish';
      card.innerHTML = `
        <div style="flex:1;min-width:0;">
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:4px;flex-wrap:wrap;">
            <strong style="font-size:0.95rem;color:var(--text-heading);">${escapeHtml(dishTitle)}</strong>
            <span style="font-size:0.7rem;padding:2px 6px;border-radius:4px;background:var(--bg-card);border:1px solid var(--border-subtle);color:var(--text-muted);">
              ${escapeHtml(alt.glycemic_impact || 'Low-to-Moderate GI')}
            </span>
          </div>
          ${alt.why_swap ? `<p style="font-size:0.775rem;color:var(--primary);margin:0 0 6px;font-style:italic;">✨ ${escapeHtml(alt.why_swap)}</p>` : ''}
          <div style="font-size:0.775rem;color:var(--text-secondary);display:flex;gap:12px;flex-wrap:wrap;">
            <span>🔥 <strong>${alt.calories}</strong> kcal</span>
            <span>🍗 <strong>${alt.protein_g}g</strong> protein</span>
            <span>🌾 <strong>${alt.carbs_g}g</strong> carbs</span>
            <span>🥑 <strong>${alt.fat_g}g</strong> fat</span>
          </div>
        </div>
        <button type="button" class="btn btn-primary btn-sm pick-swap-btn" style="white-space:nowrap;font-size:0.8rem;">
          Select Dish
        </button>
      `;

      card.querySelector('.pick-swap-btn').addEventListener('click', () => {
        meal.name = dishTitle;
        meal.dish = dishTitle;
        meal.calories = alt.calories;
        meal.protein_g = alt.protein_g;
        meal.carbs_g = alt.carbs_g;
        meal.fat_g = alt.fat_g;
        meal.fiber_g = alt.fiber_g;
        // Take the server's portions with the new ingredients; keeping the old
        // dish's portions_g would describe food that is no longer on the plate.
        meal.ingredients = alt.ingredients || [];
        meal.portions_g = alt.portions_g || {};
        meal.household_measures = alt.household_measures || {};
        meal.nutrition_confidence = alt.nutrition_confidence || 'estimated';
        meal.swapped = true;
        // The grocery list was built from the old ingredients.
        state.groceryResponse = null;
        toast.success(`Swapped dish with ${dishTitle}!`);
        close();
        if (typeof onSwapCompleted === 'function') onSwapCompleted();
      });

      listContainer.appendChild(card);
    });

  } catch (err) {
    listContainer.innerHTML = `<div class="alert alert-danger">Failed to fetch swaps: ${escapeHtml(err.message)}</div>`;
  }
}

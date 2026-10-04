// src/steps/step2-preferences.js
import { escapeHtml, putJSON } from '../api.js';
import { state } from '../state.js';
import { busyButton } from '../ui.js';
import { goToStep, renderWizardStepper } from '../main.js';
import { t } from '../i18n.js';
import { attachVoiceInput, renderVoiceLanguagePicker } from '../voice-input.js';

const CUISINES = [
  'North Indian', 'South Indian', 'Bengali', 'Gujarati', 'Maharashtrian',
  'Rajasthani', 'Punjabi', 'Andhra', 'Kerala', 'Tamil Nadu', 'Odia',
  'Assamese', 'Kashmiri', 'Goan', 'Bihari', 'Chhattisgarhi', 'Other',
];

/** Tap-to-add chips: faster than typing on a phone, and they seed the mic. */
const QUICK_SUGGESTIONS = {
  likes: ['Paneer', 'Dal', 'Curd', 'Roti', 'Rice', 'Palak', 'Oats', 'Banana',
          'Rajma', 'Chana', 'Egg', 'Idli', 'Poha', 'Sprouts'],
  dislikes: ['Karela', 'Bhindi', 'Baingan', 'Lauki', 'Tinda', 'Methi',
             'Mushroom', 'Capsicum'],
  allergies: ['Peanut', 'Milk / Lactose', 'Gluten / Wheat', 'Soy', 'Egg',
              'Fish', 'Shellfish', 'Tree nuts', 'Sesame', 'Mustard'],
  pantry: ['Atta', 'Rice', 'Toor Dal', 'Moong Dal', 'Chana Dal', 'Rajma',
           'Besan', 'Poha', 'Suji', 'Mustard Oil', 'Ghee', 'Onion', 'Tomato',
           'Potato', 'Curd', 'Milk', 'Sugar', 'Tea'],
};

export function renderPreferences(root) {
  renderWizardStepper(root, 2);

  const p = state.preferenceProfile || {};
  const cuisine = p.regional_cuisine || 'North Indian';
  const isCustomCuisine = cuisine && !CUISINES.includes(cuisine);

  const wrapper = document.createElement('div');
  wrapper.innerHTML = `
    <h2 class="step-header">🥗 ${escapeHtml(t('prefs.title'))}</h2>
    <p class="step-description">${escapeHtml(t('prefs.description'))}</p>

    <div id="voiceLangSlot" class="voice-lang-slot"></div>

    <div class="section-card">
      <h3>🍽️ ${escapeHtml(t('prefs.dietType'))}</h3>

      <div class="choice-grid" id="dietChoices" role="radiogroup" aria-label="${escapeHtml(t('prefs.dietType'))}">
        ${[
          ['vegetarian', '🟢', t('prefs.veg')],
          ['eggetarian', '🟡', t('prefs.egg')],
          ['non_vegetarian', '🔴', t('prefs.nonveg')],
          ['vegan', '🌱', t('prefs.vegan')],
          ['jain', '🙏', 'Jain'],
          ['sattvic', '🪷', 'Sattvic'],
          ['pescatarian', '🐟', 'Pescatarian'],
          ['halal', '☪️', 'Halal'],
        ].map(([val, icon, label]) => `
          <button type="button" role="radio" class="choice-card${(p.dietary_preference || 'vegetarian') === val ? ' active' : ''}"
                  data-value="${val}" aria-checked="${(p.dietary_preference || 'vegetarian') === val}">
            <span class="choice-icon" aria-hidden="true">${icon}</span>
            <span class="choice-label">${escapeHtml(label)}</span>
          </button>
        `).join('')}
      </div>

      <div class="form-row form-row-3" style="margin-top:1.2rem;">
        <div class="form-group">
          <label for="regionalCuisine">${escapeHtml(t('prefs.cuisine'))}</label>
          <select id="regionalCuisine">
            ${CUISINES.map((c) => `<option value="${escapeHtml(c)}" ${
              (isCustomCuisine ? 'Other' : cuisine) === c ? 'selected' : ''
            }>${escapeHtml(c)}</option>`).join('')}
          </select>
        </div>

        <div class="form-group">
          <label for="cookingSkill">${escapeHtml(t('prefs.skill'))}</label>
          <select id="cookingSkill">
            <option value="beginner" ${p.cooking_skill === 'beginner' ? 'selected' : ''}>${escapeHtml(t('prefs.beginner'))}</option>
            <option value="intermediate" ${(p.cooking_skill || 'intermediate') === 'intermediate' ? 'selected' : ''}>${escapeHtml(t('prefs.intermediate'))}</option>
            <option value="advanced" ${p.cooking_skill === 'advanced' ? 'selected' : ''}>${escapeHtml(t('prefs.advanced'))}</option>
          </select>
        </div>

        <div class="form-group">
          <label for="budgetPreference">${escapeHtml(t('prefs.budget'))}</label>
          <select id="budgetPreference">
            <option value="low" ${p.budget === 'low' ? 'selected' : ''}>${escapeHtml(t('prefs.budget.low'))}</option>
            <option value="medium" ${(p.budget || 'medium') === 'medium' ? 'selected' : ''}>${escapeHtml(t('prefs.budget.medium'))}</option>
            <option value="high" ${p.budget === 'high' ? 'selected' : ''}>${escapeHtml(t('prefs.budget.high'))}</option>
          </select>
        </div>
      </div>

      <div class="form-group" id="customCuisineGroup" style="display:none;">
        <label for="customCuisine">${escapeHtml(t('prefs.customCuisine'))}</label>
        <input type="text" id="customCuisine" placeholder="e.g. Kumaoni, Sindhi, Coorgi"
               value="${isCustomCuisine ? escapeHtml(cuisine) : ''}" />
      </div>
    </div>

    <div class="section-card">
      <h3>😋 ${escapeHtml(t('prefs.likes'))} &amp; ${escapeHtml(t('prefs.dislikes'))}</h3>

      <div class="form-row form-row-2">
        ${voiceFieldMarkup({
          id: 'likes', label: t('prefs.likes'),
          placeholder: t('prefs.likesPlaceholder'),
          value: (p.likes || []).join(', '), suggestKey: 'likes',
        })}
        ${voiceFieldMarkup({
          id: 'dislikes', label: t('prefs.dislikes'),
          placeholder: t('prefs.dislikesPlaceholder'),
          value: (p.dislikes || []).join(', '), suggestKey: 'dislikes',
        })}
      </div>
    </div>

    <div class="section-card">
      <h3>⚠️ ${escapeHtml(t('prefs.allergies'))}</h3>
      <p class="field-help">
        Anything listed here is excluded from every meal. If you have had a severe
        reaction, tell your doctor too — this app cannot manage anaphylaxis risk.
      </p>
      ${voiceFieldMarkup({
        id: 'allergies', label: t('prefs.allergies'),
        placeholder: t('prefs.allergiesPlaceholder'),
        value: (p.allergies || []).join(', '), suggestKey: 'allergies',
        full: true,
      })}
    </div>

    <div class="section-card">
      <h3>🧺 ${escapeHtml(t('prefs.pantry'))}</h3>
      <p class="field-help">
        We build the plan around what you already have, so your grocery list stays small.
      </p>
      ${voiceFieldMarkup({
        id: 'pantryIngredients', label: t('prefs.pantry'),
        placeholder: t('prefs.pantryPlaceholder'),
        value: (p.pantry_ingredients || []).join(', '), suggestKey: 'pantry',
        full: true,
      })}

      <div class="btn-group" style="margin-top:1.5rem;">
        <button class="btn btn-secondary" id="backBtn">← ${escapeHtml(t('common.back'))}</button>
        <button class="btn btn-primary" id="savePrefsBtn">${escapeHtml(t('prefs.analyse'))} →</button>
      </div>
    </div>
  `;
  root.appendChild(wrapper);

  document.getElementById('voiceLangSlot').appendChild(renderVoiceLanguagePicker());

  /* ── Diet type cards ─────────────────────────────────────────────── */
  const dietChoices = document.getElementById('dietChoices');
  let dietValue = p.dietary_preference || 'vegetarian';
  dietChoices.addEventListener('click', (e) => {
    const card = e.target.closest('.choice-card');
    if (!card) return;
    dietValue = card.dataset.value;
    dietChoices.querySelectorAll('.choice-card').forEach((c) => {
      const on = c === card;
      c.classList.toggle('active', on);
      c.setAttribute('aria-checked', String(on));
    });
    renderDietNote(dietValue);
  });
  renderDietNote(dietValue);

  /* ── Custom cuisine toggle ───────────────────────────────────────── */
  const regSelect = document.getElementById('regionalCuisine');
  const customGroup = document.getElementById('customCuisineGroup');
  const toggleCustom = () => {
    customGroup.style.display = regSelect.value === 'Other' ? 'block' : 'none';
  };
  regSelect.addEventListener('change', toggleCustom);
  toggleCustom();

  /* ── Voice on every text field ───────────────────────────────────── */
  // This is the point of the step: each box below can be filled by speaking,
  // in English or Hindi, without touching the keyboard.
  attachVoiceInput(document.getElementById('likes'), { list: true });
  attachVoiceInput(document.getElementById('dislikes'), { list: true });
  attachVoiceInput(document.getElementById('allergies'), { list: true });
  attachVoiceInput(document.getElementById('pantryIngredients'), { list: true });
  attachVoiceInput(document.getElementById('customCuisine'), { replace: true });

  /* ── Tap-to-add suggestion chips ─────────────────────────────────── */
  wrapper.querySelectorAll('[data-suggest-for]').forEach((box) => {
    const targetId = box.dataset.suggestFor;
    const field = document.getElementById(targetId);
    box.addEventListener('click', (e) => {
      const chip = e.target.closest('.suggest-chip');
      if (!chip || !field) return;
      const term = chip.dataset.term;
      const items = splitList(field.value);
      const idx = items.findIndex((x) => x.toLowerCase() === term.toLowerCase());
      if (idx >= 0) items.splice(idx, 1);
      else items.push(term);
      field.value = items.join(', ');
      field.dataset.voiceBase = field.value;
      chip.classList.toggle('active', idx < 0);
    });
    // Reflect anything already present in the field.
    const existing = splitList(field ? field.value : '').map((x) => x.toLowerCase());
    box.querySelectorAll('.suggest-chip').forEach((chip) => {
      chip.classList.toggle('active', existing.includes(chip.dataset.term.toLowerCase()));
    });
  });

  /* ── Navigation ──────────────────────────────────────────────────── */
  document.getElementById('backBtn').addEventListener('click', () => goToStep(1));

  document.getElementById('savePrefsBtn').addEventListener('click', async () => {
    const regionalVal = regSelect.value;
    const regional_cuisine = regionalVal === 'Other'
      ? (document.getElementById('customCuisine').value.trim() || 'Other')
      : regionalVal;

    state.preferenceProfile = {
      likes: splitList(document.getElementById('likes').value),
      dislikes: splitList(document.getElementById('dislikes').value),
      dietary_preference: dietValue,
      allergies: splitList(document.getElementById('allergies').value),
      pantry_ingredients: splitList(document.getElementById('pantryIngredients').value),
      budget: document.getElementById('budgetPreference').value,
      cooking_skill: document.getElementById('cookingSkill').value,
      regional_cuisine,
      // Kept from onboarding; edited there or in the profile.
      fasting_mode: state.preferenceProfile?.fasting_mode || 'none',
      fasting_days: state.preferenceProfile?.fasting_days || [],
      ...(state.preferenceProfile?.household_size ? { household_size: state.preferenceProfile.household_size } : {}),
      ...(state.preferenceProfile?.cook ? { cook: state.preferenceProfile.cook } : {}),
    };

    // Diet type changes iron/zinc bioavailability and B12 attainability, so a
    // previously computed nutrient panel is now stale.
    state.nutrientResponse = null;
    if (state.healthProfile && state.healthProfile.weight_kg) {
      const saved = await putJSON('/api/profile', {
        health_profile: state.healthProfile,
        preference_profile: state.preferenceProfile,
      });
      if (!saved) return;
      state.nutrientResponse = saved.nutrients;
    }
    goToStep(3);
  });

  /* ── helpers ─────────────────────────────────────────────────────── */

  function renderDietNote(value) {
    const existing = document.getElementById('dietNote');
    if (existing) existing.remove();
    const notes = {
      vegan:
        'Vegan diets need a B12 supplement or fortified food — B12 is not '
        + 'present in unfortified plant foods. We also raise your iron and zinc '
        + 'targets, because phytate in cereals and pulses lowers absorption.',
      vegetarian:
        'On a lacto-vegetarian diet your B12 comes almost entirely from milk '
        + 'and curd, so we keep dairy in the plan.',
      non_vegetarian:
        'Haem iron from meat and fish is absorbed several times better than '
        + 'plant iron, so your iron target is a little lower.',
      eggetarian:
        'Eggs add B12, choline and easily absorbed protein, which makes '
        + 'several targets easier to reach.',
      jain:
        'No onion, garlic, potato, carrot, ginger or other root vegetables, '
        + 'no honey or mushrooms. B12 comes from milk and curd, so dairy stays in.',
      sattvic:
        'Vegetarian without onion or garlic. We use hing, ginger and fresh '
        + 'herbs for flavour.',
      pescatarian:
        'Fish and eggs but no meat or poultry. Fatty fish such as mackerel '
        + '(bangda) and sardine (mathi) add omega-3.',
      halal:
        'No pork or alcohol. Buy meat from a halal source: a meal plan cannot '
        + 'check how it was slaughtered.',
    };
    if (!notes[value]) return;
    const note = document.createElement('div');
    note.id = 'dietNote';
    note.className = 'inline-note';
    note.innerHTML = `<span aria-hidden="true">💡</span><span>${escapeHtml(notes[value])}</span>`;
    dietChoices.insertAdjacentElement('afterend', note);
  }
}

/** Markup for one voice-enabled list field plus its suggestion chips. */
function voiceFieldMarkup({ id, label, placeholder, value, suggestKey, full = false }) {
  const suggestions = QUICK_SUGGESTIONS[suggestKey] || [];
  return `
    <div class="form-group${full ? ' form-group-full' : ''}">
      <label for="${id}">
        ${escapeHtml(label)}
        <span class="label-hint">${escapeHtml(t('common.speakOrType'))} · ${escapeHtml(t('common.commaSeparated'))}</span>
      </label>
      <textarea id="${id}" rows="3" placeholder="${escapeHtml(placeholder)}">${escapeHtml(value)}</textarea>
      ${suggestions.length ? `
        <div class="suggest-chips" data-suggest-for="${id}">
          ${suggestions.map((s) => `
            <button type="button" class="suggest-chip" data-term="${escapeHtml(s)}">${escapeHtml(s)}</button>
          `).join('')}
        </div>` : ''}
    </div>
  `;
}

function splitList(text) {
  return String(text || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
}

// src/steps/step5-grocery.js
import { postJSON, escapeHtml, toast } from '../api.js';
import { state } from '../state.js';
import { goToStep, renderWizardStepper } from '../main.js';
import { t } from '../i18n.js';
import {
  emptyState, errorState, busyButton, inr, sectionHeader, budgetVerdict, skeleton,
} from '../ui.js';

// Ordered the way a kirana shop and a sabzi mandi are actually laid out, so the
// list reads as a shopping route rather than an alphabetical dump.
const CATEGORY_ORDER = [
  'Grains & Flours', 'Pulses & Legumes', 'Vegetables', 'Fruits',
  'Dairy & Eggs', 'Meat & Fish', 'Oils & Ghee', 'Spices & Masala',
  'Nuts & Seeds', 'Others', 'General',
];

const CATEGORY_ICONS = {
  'Grains & Flours': '🌾', 'Pulses & Legumes': '🫘', 'Vegetables': '🥬',
  'Fruits': '🍎', 'Dairy & Eggs': '🥛', 'Meat & Fish': '🍗',
  'Oils & Ghee': '🫒', 'Spices & Masala': '🌶️', 'Nuts & Seeds': '🥜',
  'Others': '🛒', 'General': '🛒',
};

// Checked items persist for the shopping trip, but only in memory — this is a
// list you walk around a market with, and losing the ticks on a tab switch is
// the fastest way to make someone stop using it.
const checkedItems = new Set();

export function renderGrocery(root) {
  renderWizardStepper(root, 5);

  const wrap = document.createElement('div');
  wrap.innerHTML = `
    <h2 class="step-header">🛒 ${escapeHtml(t('grocery.title'))}</h2>
    <p class="step-description">${escapeHtml(t('grocery.description'))}</p>
    <div id="groceryBody"></div>
  `;
  root.appendChild(wrap);
  const body = wrap.querySelector('#groceryBody');

  if (state.groceryResponse) {
    display(state.groceryResponse);
  } else if (!state.mealPlanResponse) {
    body.innerHTML = `<div class="section-card">${emptyState({
      icon: '🍽️', title: t('grocery.empty'), body: t('grocery.emptyBody'),
      actionLabel: t('nav.mealplan'), actionId: 'goMealBtn',
    })}</div>`;
    body.querySelector('#goMealBtn').addEventListener('click', () => goToStep(4));
  } else {
    body.innerHTML = `<div class="section-card">${emptyState({
      icon: '🛒', title: t('grocery.empty'),
      body: t('grocery.description'),
      actionLabel: t('grocery.generate'), actionId: 'genGroceryBtn',
    })}</div>`;
    body.querySelector('#genGroceryBtn').addEventListener('click', load);
  }

  async function load() {
    body.innerHTML = `<div class="section-card">${skeleton('list', 6)}</div>`;
    try {
      const resp = await postJSON('/generate-grocery-list', {
        user_id: state.userId,
        meal_plan: state.mealPlanResponse,
        preference_profile: state.preferenceProfile,
      }, { userId: state.userId });
      state.groceryResponse = resp;
      display(resp);
    } catch (err) {
      errorState(body, err, load);
    }
  }

  function display(resp) {
    const items = resp.items || [];
    if (!items.length) {
      body.innerHTML = `<div class="section-card">${emptyState({
        icon: '🛒', title: t('grocery.empty'), body: t('grocery.emptyBody'),
        actionLabel: t('common.regenerate'), actionId: 'genGroceryBtn',
      })}</div>`;
      body.querySelector('#genGroceryBtn').addEventListener('click', load);
      return;
    }

    // The total covers priced items only. It used to include a flat Rs 8 for
    // anything the catalogue did not know, which read exactly like a real
    // price; now those items are named instead of quietly averaged in.
    const total = Number(resp.total_estimated_cost_inr || resp.total_cost || 0);
    const unpriced = Array.isArray(resp.unpriced_items) ? resp.unpriced_items : [];
    const perDay = total / 7;
    const verdict = budgetVerdict(perDay, state.preferenceProfile?.budget || 'medium');

    // Items already in the pantry shouldn't be bought again. The API doesn't
    // mark them, so match against what the user told us they have.
    const pantry = new Set(
      (state.preferenceProfile?.pantry_ingredients || [])
        .map((p) => String(p).trim().toLowerCase()));
    const have = items.filter((i) => pantry.has(String(i.ingredient || '').trim().toLowerCase()));
    const buy = items.filter((i) => !pantry.has(String(i.ingredient || '').trim().toLowerCase()));

    const grouped = {};
    buy.forEach((item) => {
      const cat = item.category || 'Uncategorised';
      (grouped[cat] ||= []).push(item);
    });
    const cats = Object.keys(grouped).sort((a, b) => {
      const ia = CATEGORY_ORDER.indexOf(a), ib = CATEGORY_ORDER.indexOf(b);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    });

    body.innerHTML = `
      <div class="section-card cost-card">
        <div class="cost-main">
          <div>
            <div class="metric-value">${escapeHtml(inr(total))}</div>
            <div class="metric-label">${escapeHtml(t('grocery.total'))} · ${escapeHtml(t('common.perWeek'))}</div>
          </div>
          <div class="cost-secondary">
            <div class="metric-value small">${escapeHtml(inr(perDay))}</div>
            <div class="metric-label">${escapeHtml(t('grocery.perDay'))}
              <span class="badge ${verdict.cls}">${escapeHtml(verdict.text)}</span>
            </div>
          </div>
        </div>
        <p class="field-help">${escapeHtml(t('grocery.priceNote'))}</p>
        ${unpriced.length ? `
          <p class="field-help" style="color:var(--warning);">
            ${escapeHtml(`${unpriced.length} item(s) are not in the price catalogue and are not counted in this total, so your basket will cost more: ${unpriced.slice(0, 6).join(', ')}${unpriced.length > 6 ? '…' : ''}`)}
          </p>` : ''}
        <div class="btn-group" style="margin-top:0.8rem;">
          <button class="btn btn-secondary btn-sm" id="copyListBtn">📋 ${escapeHtml(t('grocery.copyList'))}</button>
          <button class="btn btn-secondary btn-sm" id="printListBtn">🖨️ ${escapeHtml(t('common.print'))}</button>
          <button class="btn btn-secondary btn-sm" id="regenGroceryBtn">🔄 ${escapeHtml(t('common.regenerate'))}</button>
        </div>
      </div>

      <div class="section-card">
        ${sectionHeader('🧾', `${t('grocery.toBuy')} (${buy.length})`,
          `<span class="progress-count" id="tickCount"></span>`)}
        ${cats.map((cat) => `
          <div class="grocery-cat">
            <h4 class="grocery-cat-head">
              <span aria-hidden="true">${CATEGORY_ICONS[cat] || '🛒'}</span>
              ${escapeHtml(cat)}
              <span class="badge badge-muted">${grouped[cat].length}</span>
            </h4>
            <ul class="grocery-list">
              ${grouped[cat].map((item) => groceryRow(item)).join('')}
            </ul>
          </div>`).join('')}
      </div>

      ${have.length ? `
        <div class="section-card">
          <div class="expandable">
            <div class="expandable-header" role="button" tabindex="0">
              <span>✅ ${escapeHtml(t('grocery.haveIt'))} (${have.length})</span><span>▼</span>
            </div>
            <div class="expandable-body">
              <div class="chip-row">${have.map((i) =>
                `<span class="chip chip-soft">${escapeHtml(i.ingredient)}</span>`).join('')}</div>
              <p class="field-help">From the pantry list you entered earlier — these are excluded from the total.</p>
            </div>
          </div>
        </div>` : ''}

      ${(resp.notes || []).length ? `
        <div class="section-card">
          <div class="expandable">
            <div class="expandable-header" role="button" tabindex="0">
              <span>💡 ${escapeHtml(t('grocery.tips'))}</span><span>▼</span>
            </div>
            <div class="expandable-body">
              <ul class="tick-list">${resp.notes.map((n) =>
                `<li>${escapeHtml(n)}</li>`).join('')}</ul>
            </div>
          </div>
        </div>` : ''}

      <div class="btn-group">
        <button class="btn btn-secondary" id="backToMeal">← ${escapeHtml(t('common.back'))}</button>
        <button class="btn btn-primary" id="toChat">${escapeHtml(t('nav.chat'))} →</button>
      </div>
    `;

    body.querySelectorAll('.expandable-header').forEach((h) =>
      h.addEventListener('click', () => h.parentElement.classList.toggle('open')));

    const updateCount = () => {
      const done = body.querySelectorAll('.grocery-item input:checked').length;
      body.querySelector('#tickCount').textContent = `${done} / ${buy.length}`;
    };
    body.querySelectorAll('.grocery-item input').forEach((cb) => {
      cb.addEventListener('change', () => {
        const key = cb.dataset.key;
        if (cb.checked) checkedItems.add(key); else checkedItems.delete(key);
        cb.closest('.grocery-item').classList.toggle('is-checked', cb.checked);
        updateCount();
      });
    });
    updateCount();

    body.querySelector('#copyListBtn').addEventListener('click', async (e) => {
      const text = cats.map((c) =>
        `${c}\n` + grouped[c].map((i) =>
          `  - ${i.ingredient}: ${i.quantity || ''}`).join('\n')).join('\n\n');
      try {
        await navigator.clipboard.writeText(text);
        toast.success(t('common.copied'));
      } catch {
        // Clipboard API needs a secure context; fall back so the button is
        // never simply dead.
        const ta = document.createElement('textarea');
        ta.value = text; document.body.appendChild(ta); ta.select();
        document.execCommand('copy'); ta.remove();
        toast.success(t('common.copied'));
      }
      e.currentTarget.blur();
    });

    body.querySelector('#printListBtn').addEventListener('click', () => window.print());
    body.querySelector('#regenGroceryBtn').addEventListener('click', () => {
      state.groceryResponse = null;
      load();
    });
    body.querySelector('#backToMeal').addEventListener('click', () => goToStep(4));
    body.querySelector('#toChat').addEventListener('click', () => goToStep(6));
  }

  function groceryRow(item) {
    const name = String(item.ingredient || '');
    const key = name.toLowerCase();
    const checked = checkedItems.has(key);
    return `
      <li class="grocery-item${checked ? ' is-checked' : ''}">
        <label>
          <input type="checkbox" data-key="${escapeHtml(key)}" ${checked ? 'checked' : ''} />
          <span class="grocery-name">${escapeHtml(name)}</span>
          <span class="grocery-qty"${item.quantity_basis === 'estimated'
            ? ' title="A rough allowance — this meal could not be matched to the composition tables"' : ''}>
            ${escapeHtml(item.quantity || '')}${item.quantity_basis === 'estimated' ? ' ~' : ''}
          </span>
          ${item.estimated_cost_inr != null
            ? `<span class="grocery-cost">${escapeHtml(inr(item.estimated_cost_inr))}</span>`
            : `<span class="grocery-cost grocery-cost-unknown" title="Not in the price catalogue, so it is not counted in the total">—</span>`}
        </label>
      </li>`;
  }
}

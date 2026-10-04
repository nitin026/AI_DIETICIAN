// src/food-log-card.js
//
// "Log what I ate": type or say it in household terms, check the items, log.
// Added in the October 2026 audit. Adherence only recorded whether a PLANNED
// meal was eaten, so off-plan food was invisible and "today's intake" was a
// guess. Nutrition is computed on the server from IFCT 2017 for standard
// household recipes; this card only collects dishes and servings.
import { getJSON, postJSON, escapeHtml, toast } from './api.js';
import { state } from './state.js';
import { todayIST } from './ui.js';
import { attachVoiceInput } from './voice-input.js';

const SLOTS = [
  ['breakfast', 'Breakfast'], ['mid_morning_snack', 'Mid-morning'], ['lunch', 'Lunch'],
  ['evening_snack', 'Evening snack'], ['dinner', 'Dinner'], ['other', 'Other'],
];

export function renderFoodLogCard(host, { onLogged } = {}) {
  let items = [];
  host.innerHTML = `
    <div class="section-card" id="foodLogCard">
      <h3>🍽️ Log what I ate</h3>
      <p class="text-muted" style="margin-top:0;">Type or say it the way you would tell a friend —
        e.g. <em>"2 roti, 1 katori dal aur ek glass chaas"</em> or <em>"do idli sambar"</em>.</p>
      <div class="form-group">
        <label for="foodLogText">What did you eat?</label>
        <textarea id="foodLogText" rows="2" maxlength="400" placeholder="2 roti, 1 katori dal, salad"></textarea>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:0.75rem;">
        <button type="button" class="btn btn-secondary btn-sm" id="foodLogParse">Read it</button>
        <input type="search" id="foodLogSearch" placeholder="…or search a dish (e.g. poha, rajma)"
               aria-label="Search a dish" style="flex:1;min-width:180px;" />
      </div>
      <div id="foodLogResults" role="listbox" aria-label="Search results"></div>
      <div id="foodLogItems"></div>
      <div id="foodLogFooter" hidden style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:0.75rem;">
        <label for="foodLogSlot" class="text-muted">Meal</label>
        <select id="foodLogSlot">${SLOTS.map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}</select>
        <button type="button" class="btn btn-primary btn-sm" id="foodLogSave">Log it</button>
      </div>
    </div>`;

  const text = host.querySelector('#foodLogText');
  attachVoiceInput(text);
  const itemsHost = host.querySelector('#foodLogItems');
  const resultsHost = host.querySelector('#foodLogResults');
  const footer = host.querySelector('#foodLogFooter');

  function draw(unresolved = []) {
    if (!items.length && !unresolved.length) {
      itemsHost.innerHTML = '';
      footer.hidden = true;
      return;
    }
    const total = items.reduce((sum, it) => sum + it.per_serving.calories * it.servings, 0);
    const protein = items.reduce((sum, it) => sum + it.per_serving.protein_g * it.servings, 0);
    itemsHost.innerHTML = `
      <ul class="food-log-list" style="list-style:none;padding:0;margin:0;">
        ${items.map((it, i) => `
          <li style="display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid var(--border-subtle);">
            <span style="flex:1;">
              <strong>${escapeHtml(it.name)}</strong>
              <span class="text-muted" style="font-size:0.8rem;"> · ${escapeHtml(it.serving)}</span>
              ${it.warning ? `<div class="alert alert-warning" style="padding:2px 6px;margin:2px 0 0;font-size:0.8rem;">${escapeHtml(it.warning)}</div>` : ''}
            </span>
            <button type="button" class="icon-btn" data-dec="${i}" aria-label="Fewer servings of ${escapeHtml(it.name)}">−</button>
            <span aria-live="polite" style="min-width:2.5ch;text-align:center;">${it.servings}</span>
            <button type="button" class="icon-btn" data-inc="${i}" aria-label="More servings of ${escapeHtml(it.name)}">+</button>
            <span style="min-width:6ch;text-align:right;">${Math.round(it.per_serving.calories * it.servings)} kcal</span>
            <button type="button" class="icon-btn" data-del="${i}" aria-label="Remove ${escapeHtml(it.name)}">✕</button>
          </li>`).join('')}
      </ul>
      ${unresolved.length ? `<p class="text-muted" style="font-size:0.85rem;">Not recognised: ${unresolved.map(escapeHtml).join(', ')} — search for them above.</p>` : ''}
      <p style="margin:0.5rem 0 0;"><strong>${Math.round(total)} kcal</strong> · ${Math.round(protein)} g protein
        <span class="text-muted" style="font-size:0.8rem;">(IFCT 2017, standard home recipes)</span></p>`;
    footer.hidden = !items.length;
  }

  itemsHost.addEventListener('click', (e) => {
    const t = e.target;
    const step = (i, delta) => {
      const next = Math.round((items[i].servings + delta) * 2) / 2;
      items[i].servings = Math.max(0.5, Math.min(20, next));
    };
    if (t.dataset.inc) step(Number(t.dataset.inc), 0.5);
    else if (t.dataset.dec) step(Number(t.dataset.dec), -0.5);
    else if (t.dataset.del) items.splice(Number(t.dataset.del), 1);
    else return;
    draw();
  });

  host.querySelector('#foodLogParse').addEventListener('click', async () => {
    const value = text.value.trim();
    if (!value) { toast.info('Type or say what you ate first.'); return; }
    const parsed = await postJSON('/api/food/parse', { text: value });
    if (!parsed) return;
    items = items.concat(parsed.items);
    draw(parsed.unresolved || []);
  });

  let searchTimer = null;
  host.querySelector('#foodLogSearch').addEventListener('input', (e) => {
    clearTimeout(searchTimer);
    const q = e.target.value.trim();
    if (q.length < 2) { resultsHost.innerHTML = ''; return; }
    searchTimer = setTimeout(async () => {
      const resp = await getJSON(`/api/food/search?q=${encodeURIComponent(q)}`, { silent: true });
      const results = resp?.results || [];
      resultsHost.innerHTML = results.map((r, i) => `
        <button type="button" class="suggest-chip" data-pick="${i}" role="option">
          ${escapeHtml(r.name)} · ${escapeHtml(r.serving)} · ${Math.round(r.per_serving.calories)} kcal
        </button>`).join('') || '<p class="text-muted">No match. Try another name.</p>';
      resultsHost.querySelectorAll('[data-pick]').forEach((btn) => btn.addEventListener('click', () => {
        items.push({ ...results[Number(btn.dataset.pick)], servings: 1 });
        resultsHost.innerHTML = '';
        host.querySelector('#foodLogSearch').value = '';
        draw();
      }));
    }, 250);
  });

  host.querySelector('#foodLogSave').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    const saved = await postJSON('/api/food/log', {
      user_id: state.userId,
      date: todayIST(),
      meal_type: host.querySelector('#foodLogSlot').value,
      items: items.map((it) => ({ dish_id: it.dish_id, servings: it.servings })),
    });
    btn.disabled = false;
    if (!saved) return;
    toast.success(`Logged ${Math.round(saved.totals.calories)} kcal, ${Math.round(saved.totals.protein_g)} g protein.`);
    items = [];
    text.value = '';
    draw();
    if (typeof onLogged === 'function') onLogged();
  });
}

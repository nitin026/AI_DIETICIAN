// src/steps/privacy-view.js
//
// Privacy & data: consent per purpose, a copy of everything, password change
// and account deletion (DPDP Act 2023 ss. 6, 11-13). None of these existed.
import { getJSON, putJSON, postJSON, deleteJSON, escapeHtml, toast } from '../api.js';
import { clearAuthSession } from '../session.js';

export function renderPrivacy(root) {
  root.innerHTML = `
    <h2 class="step-header">🔒 Privacy and your data</h2>
    <p class="step-description">Choose what we may do with your data, get a copy of it, or delete your account.
      <a href="privacy.html" target="_blank" rel="noopener">Read the privacy notice</a>.</p>
    <div class="section-card" id="consentCard"><p class="text-muted">Loading…</p></div>

    <div class="section-card">
      <h3>📦 Get a copy of your data</h3>
      <p>Everything we hold about you — profile, logs, chats, lab values, consents — as a JSON file.</p>
      <button type="button" class="btn btn-secondary" id="exportBtn">Download my data</button>
    </div>

    <div class="section-card">
      <h3>🔑 Change password</h3>
      <div class="form-row form-row-2">
        <div class="form-group"><label for="pwCurrent">Current password</label>
          <input type="password" id="pwCurrent" autocomplete="current-password" /></div>
        <div class="form-group"><label for="pwNew">New password (8–72 characters)</label>
          <input type="password" id="pwNew" autocomplete="new-password" minlength="8" maxlength="72" /></div>
      </div>
      <p class="text-muted" style="font-size:0.85rem;">This signs you out on every device.</p>
      <button type="button" class="btn btn-secondary" id="pwBtn">Change password</button>
    </div>

    <div class="section-card" style="border:1px solid var(--danger);">
      <h3>🗑️ Delete my account</h3>
      <p>Permanently erases your profile, plans, logs, chats, lab values and consents. This cannot be undone.
        Download a copy first if you want one.</p>
      <div class="form-row form-row-2">
        <div class="form-group"><label for="delConfirm">Type DELETE to confirm</label>
          <input type="text" id="delConfirm" autocomplete="off" /></div>
        <div class="form-group"><label for="delPassword">Password</label>
          <input type="password" id="delPassword" autocomplete="current-password" /></div>
      </div>
      <button type="button" class="btn" id="delBtn" style="background:var(--danger);color:#fff;">Delete my account</button>
    </div>`;

  loadConsents();

  async function loadConsents() {
    const card = root.querySelector('#consentCard');
    const view = await getJSON('/api/me/consents');
    if (!view) { card.innerHTML = '<p>Your choices could not be loaded.</p>'; return; }
    card.innerHTML = `
      <h3>✅ What we may do</h3>
      ${view.needs_consent ? '<div class="alert alert-info">Please review and save your choices (privacy notice version ' + escapeHtml(view.notice_version) + ').</div>' : ''}
      <form id="consentForm">
        ${view.purposes.map((p) => `
          <label style="display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-bottom:1px solid var(--border-subtle);">
            <input type="checkbox" name="${escapeHtml(p.purpose)}" ${p.granted || (p.required && view.needs_consent) ? 'checked' : ''}
                   ${p.required ? 'required' : ''} />
            <span><strong>${escapeHtml(p.title)}</strong>${p.required ? ' (required)' : ''}<br>
              <span class="text-muted" style="font-size:0.85rem;">${escapeHtml(p.description)}</span></span>
          </label>`).join('')}
        <button type="submit" class="btn btn-primary" style="margin-top:0.75rem;">Save my choices</button>
      </form>`;
    card.querySelector('#consentForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const decisions = {};
      view.purposes.forEach((p) => {
        decisions[p.purpose] = e.target.querySelector(`[name="${p.purpose}"]`).checked;
      });
      if (!decisions.core_service) {
        toast.info('The first item is needed to run the service. To stop entirely, delete your account below.');
        return;
      }
      const saved = await putJSON('/api/me/consents', { decisions });
      if (saved) { toast.success('Your choices are saved.'); loadConsents(); }
    });
  }

  root.querySelector('#exportBtn').addEventListener('click', async () => {
    const data = await getJSON('/api/me/export');
    if (!data) return;
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `ai-dietitian-my-data-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  });

  root.querySelector('#pwBtn').addEventListener('click', async () => {
    const done = await postJSON('/api/me/password', {
      current_password: root.querySelector('#pwCurrent').value,
      new_password: root.querySelector('#pwNew').value,
    });
    if (!done) return;
    toast.success('Password changed. Please sign in again.');
    clearAuthSession();
    window.location.reload();
  });

  root.querySelector('#delBtn').addEventListener('click', async () => {
    const confirm = root.querySelector('#delConfirm').value;
    if (confirm !== 'DELETE') { toast.info('Type DELETE to confirm.'); return; }
    const done = await deleteJSON('/api/me', {
      confirm, password: root.querySelector('#delPassword').value,
    });
    if (!done) return;  // the shared helper has already shown the reason
    toast.success('Your account and data have been deleted.');
    clearAuthSession();
    window.location.reload();
  });
}

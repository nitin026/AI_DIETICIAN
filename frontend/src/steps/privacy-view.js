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

    <div class="section-card" id="teamCard">
      <h3>🩺 My care team</h3>
      <div id="teamBody"><p class="text-muted">Loading…</p></div>
      <form id="teamForm" class="form-row form-row-2" style="align-items:end;margin-top:0.5rem;">
        <div class="form-group"><label for="teamEmail">Your dietitian's or doctor's email</label>
          <input type="email" id="teamEmail" required autocomplete="off" /></div>
        <div class="form-group"><button type="submit" class="btn btn-secondary">Add to my care team</button></div>
      </form>
      <p class="text-muted" style="font-size:0.85rem;">Only verified, registered clinicians can be added, and only while
        "Share with my care team" is switched on above. Switching it off stops their access immediately.</p>
    </div>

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

    <div class="section-card" id="phoneCard">
      <h3>📱 Mobile number for reminders</h3>
      <div id="phoneStatus"><p class="text-muted">Loading…</p></div>
      <div class="form-row form-row-3" style="align-items:end;">
        <div class="form-group"><label for="phoneInput">Indian mobile number</label>
          <input type="tel" id="phoneInput" inputmode="numeric" autocomplete="tel" placeholder="98123 45678" maxlength="16" /></div>
        <div class="form-group"><label for="phoneChannel">Send the code by</label>
          <select id="phoneChannel"><option value="sms">SMS</option><option value="whatsapp">WhatsApp</option></select></div>
        <div class="form-group"><button type="button" class="btn btn-secondary" id="phoneSendBtn">Send code</button></div>
      </div>
      <div class="form-row form-row-2" id="phoneCodeRow" style="align-items:end;" hidden>
        <div class="form-group"><label for="phoneCode">6-digit code</label>
          <input type="text" id="phoneCode" inputmode="numeric" autocomplete="one-time-code" maxlength="6" /></div>
        <div class="form-group"><button type="button" class="btn btn-primary" id="phoneVerifyBtn">Verify</button></div>
      </div>
      <p class="text-muted" style="font-size:0.85rem;">Reminders go only to this number, only while "Reminders" is on
        above. Reply STOP to any reminder to end them.</p>
    </div>

    <details class="section-card" id="clinicianCard">
      <summary><strong>👩‍⚕️ Are you a doctor or dietitian?</strong></summary>
      <div id="clinicianStatus" style="margin-top:0.5rem;"></div>
      <p>Clinic tools open only after we check your registration with the council's register.</p>
      <form id="clinicianForm">
        <div class="form-row form-row-3">
          <div class="form-group"><label for="profession">I am a</label>
            <select id="profession" name="profession"><option value="doctor">Doctor</option>
              <option value="dietitian">Dietitian / nutritionist</option></select></div>
          <div class="form-group"><label for="regNumber">Registration number</label>
            <input type="text" id="regNumber" name="regNumber" required minlength="3" maxlength="64" /></div>
          <div class="form-group"><label for="regCouncil">Council or body</label>
            <input type="text" id="regCouncil" name="regCouncil" required maxlength="80"
                   placeholder="e.g. NMC, Maharashtra Medical Council, IDA" /></div>
        </div>
        <button type="submit" class="btn btn-secondary">Send for verification</button>
      </form>
    </details>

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
  loadTeam();
  loadClinicianStatus();
  loadPhone();

  async function loadPhone() {
    const box = root.querySelector('#phoneStatus');
    const info = await getJSON('/api/me/phone', { silent: true });
    if (!info) { box.innerHTML = '<p class="text-muted">Could not be loaded.</p>'; return; }
    box.innerHTML = info.verified
      ? `<p>✅ Verified: <strong>${escapeHtml(info.phone)}</strong>
           <button type="button" class="btn btn-sm btn-secondary" id="phoneRemoveBtn">Remove</button></p>
         ${info.reminders_consent ? '' : '<div class="alert alert-info">Reminders are off in your choices above, so nothing will be sent.</div>'}`
      : '<p class="text-muted">No verified number. Add one to get reminders on WhatsApp or SMS.</p>';
    box.querySelector('#phoneRemoveBtn')?.addEventListener('click', async () => {
      if (await deleteJSON('/api/me/phone')) { toast.success('Number removed.'); loadPhone(); }
    });
  }

  root.querySelector('#phoneSendBtn').addEventListener('click', async () => {
    const sent = await postJSON('/api/me/phone', {
      phone: root.querySelector('#phoneInput').value.trim(),
      channel: root.querySelector('#phoneChannel').value,
    });
    if (!sent) return;
    root.querySelector('#phoneCodeRow').hidden = false;
    // Development only: mock mode sends nothing, so the server returns the code.
    if (sent.dev_code) root.querySelector('#phoneCode').value = sent.dev_code;
    toast.info(sent.status === 'sent' ? `Code sent to ${sent.sent_to}.` : `The code could not be sent (${sent.status}).`);
  });

  root.querySelector('#phoneVerifyBtn').addEventListener('click', async () => {
    const done = await postJSON('/api/me/phone/verify', { code: root.querySelector('#phoneCode').value.trim() });
    if (done) {
      toast.success('Number verified.');
      root.querySelector('#phoneCodeRow').hidden = true;
      loadPhone();
    }
  });

  async function loadTeam() {
    const body = root.querySelector('#teamBody');
    const team = await getJSON('/api/care/team', { silent: true });
    if (!team) { body.innerHTML = '<p>Your care team could not be loaded.</p>'; return; }
    const warning = team.sharing_consent ? '' :
      '<div class="alert alert-info">Sharing with a care team is off, so no clinician can see your data.</div>';
    body.innerHTML = warning + (team.members.length
      ? '<ul style="list-style:none;padding:0;margin:0;">' + team.members.map((m) => `
          <li style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--border-subtle);">
            <span><strong>${escapeHtml(m.name || 'Clinician')}</strong>
              <span class="text-muted" style="font-size:0.85rem;">${escapeHtml(m.registration_council || '')}</span></span>
            <button type="button" class="btn btn-sm btn-secondary" data-remove="${escapeHtml(m.clinician_id)}">Remove</button>
          </li>`).join('') + '</ul>'
      : '<p class="text-muted">No clinician can see your data.</p>');
    body.querySelectorAll('[data-remove]').forEach((btn) => btn.addEventListener('click', async () => {
      if (await deleteJSON(`/api/care/team/${encodeURIComponent(btn.dataset.remove)}`)) {
        toast.success('Removed from your care team.');
        loadTeam();
      }
    }));
  }

  root.querySelector('#teamForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const added = await postJSON('/api/care/team', { clinician_email: root.querySelector('#teamEmail').value.trim() });
    if (added) {
      toast.success(`${added.name || 'Clinician'} can now see your plan and logs.`);
      e.target.reset();
      loadTeam();
    }
  });

  async function loadClinicianStatus() {
    const card = root.querySelector('#clinicianCard');
    const app = await getJSON('/api/clinicians/me', { silent: true });
    if (!app) { card.hidden = true; return; }
    const status = {
      verified: '<div class="alert alert-success">Your registration is verified.</div>',
      pending: '<div class="alert alert-info">Your registration is waiting for verification.</div>',
      none: '',
    }[app.status] || '';
    card.querySelector('#clinicianStatus').innerHTML = status;
  }

  root.querySelector('#clinicianForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    const saved = await postJSON('/api/clinicians/apply', {
      profession: f.profession.value,
      registration_number: f.regNumber.value.trim(),
      registration_council: f.regCouncil.value.trim(),
    });
    if (saved) { toast.success('Sent for verification.'); loadClinicianStatus(); }
  });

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

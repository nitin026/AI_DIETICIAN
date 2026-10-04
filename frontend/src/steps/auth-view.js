/**
 * src/steps/auth-view.js
 * User Authentication UI: Login and Sign Up.
 */

import { postJSON, escapeHtml, toast } from '../api.js';
import { setAuthSession, isAuthenticated } from '../session.js';
import { state } from '../state.js';

export function renderAuth(root, onAuthenticated) {
  let isSignUp = false;

  function render() {
    root.innerHTML = `
      <div class="auth-container" style="max-width:460px;margin:2rem auto;padding:1.5rem;">
        <div class="section-card auth-card" style="padding:2rem;">
          <div style="text-align:center;margin-bottom:1.5rem;">
            <div style="font-size:3rem;margin-bottom:0.5rem;">🥗</div>
            <h2 class="auth-title" style="margin:0 0 0.5rem 0;font-size:1.6rem;">
              ${isSignUp ? 'Create your Account' : 'Welcome to AI Dietitian'}
            </h2>
            <p class="text-muted" style="margin:0;font-size:0.95rem;">
              ${isSignUp 
                ? 'Sign up to get personalized Indian nutrition & your AI Coach.' 
                : 'Log in to access your personal dashboard & AI Nutrition Coach.'}
            </p>
          </div>

          <div id="authAlert" class="alert alert-danger" style="display:none;margin-bottom:1rem;" role="alert"></div>

          <form id="authForm" novalidate>
            ${isSignUp ? `
              <div class="form-group" style="margin-bottom:1rem;">
                <label for="authName" style="display:block;margin-bottom:0.35rem;font-weight:600;">Full Name</label>
                <input type="text" id="authName" class="form-control" placeholder="e.g. Rahul Sharma" required style="width:100%;padding:0.7rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
              </div>
            ` : ''}

            <div class="form-group" style="margin-bottom:1rem;">
              <label for="authEmail" style="display:block;margin-bottom:0.35rem;font-weight:600;">Email Address</label>
              <input type="email" id="authEmail" class="form-control" placeholder="name@example.com" required autocomplete="email" style="width:100%;padding:0.7rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
            </div>

            <div class="form-group" style="margin-bottom:1rem;">
              <label for="authPassword" style="display:block;margin-bottom:0.35rem;font-weight:600;">Password</label>
              <input type="password" id="authPassword" class="form-control" placeholder="${isSignUp ? 'At least 8 characters' : 'Enter your password'}" required autocomplete="${isSignUp ? 'new-password' : 'current-password'}" style="width:100%;padding:0.7rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
            </div>

            ${isSignUp ? `
              <div class="form-group" style="margin-bottom:1.25rem;">
                <label for="authConfirmPassword" style="display:block;margin-bottom:0.35rem;font-weight:600;">Confirm Password</label>
                <input type="password" id="authConfirmPassword" class="form-control" placeholder="Re-enter your password" required autocomplete="new-password" style="width:100%;padding:0.7rem;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);background:var(--bg-input);color:var(--text-primary);" />
              </div>

              <!-- Itemised consent (DPDP Act 2023 s.6). Each is separate; only
                   the first is needed to run the service at all. -->
              <fieldset class="consent-box" style="border:1px solid var(--border-subtle);border-radius:var(--radius-sm);padding:0.75rem;margin-bottom:1.25rem;">
                <legend style="font-weight:600;padding:0 0.25rem;">Your privacy choices</legend>
                <label style="display:flex;gap:8px;align-items:flex-start;margin-bottom:0.5rem;">
                  <input type="checkbox" id="consentCore" required />
                  <span>Store my health details to run my nutrition plan <strong>(required)</strong></span>
                </label>
                <label style="display:flex;gap:8px;align-items:flex-start;margin-bottom:0.5rem;">
                  <input type="checkbox" id="consentAi" />
                  <span>Use AI providers for meal plans, the coach and photo/report reading (they never get my name or contact details)</span>
                </label>
                <label style="display:flex;gap:8px;align-items:flex-start;margin-bottom:0.5rem;">
                  <input type="checkbox" id="consentReminders" />
                  <span>Send me reminders</span>
                </label>
                <label style="display:flex;gap:8px;align-items:flex-start;">
                  <input type="checkbox" id="consentResearch" />
                  <span>Use my de-identified data to improve the service</span>
                </label>
                <p style="font-size:0.8rem;margin:0.5rem 0 0;">
                  <a href="privacy.html" target="_blank" rel="noopener">Read the privacy notice</a> — who receives your data, for what, and your rights. You can change these any time.
                </p>
              </fieldset>
            ` : ''}

            <button type="submit" id="authSubmitBtn" class="btn btn-primary" style="width:100%;padding:0.75rem;font-size:1rem;font-weight:600;display:flex;align-items:center;justify-content:center;gap:0.5rem;">
              <span>${isSignUp ? 'Create Account & Begin' : 'Log In to Dashboard'}</span>
              <span id="authSpinner" class="spinner" style="display:none;width:16px;height:16px;"></span>
            </button>
          </form>

          <div style="margin-top:1.5rem;text-align:center;padding-top:1rem;border-top:1px solid var(--border-subtle);">
            <p style="margin:0;font-size:0.95rem;color:var(--text-secondary);">
              ${isSignUp ? 'Already have an account?' : "Don't have an account yet?"}
              <button type="button" id="toggleAuthModeBtn" class="btn-link" style="background:none;border:none;color:var(--primary);font-weight:600;cursor:pointer;padding:0 0.25rem;text-decoration:underline;">
                ${isSignUp ? 'Log In' : 'Sign Up'}
              </button>
            </p>
          </div>
        </div>

        <p style="text-align:center;font-size:0.8rem;color:var(--text-muted);margin-top:1.5rem;">
          ⚕️ Private & secure nutrition guidance based on ICMR-NIN guidelines.
        </p>
      </div>
    `;

    const form = root.querySelector('#authForm');
    const alertDiv = root.querySelector('#authAlert');
    const toggleBtn = root.querySelector('#toggleAuthModeBtn');
    const submitBtn = root.querySelector('#authSubmitBtn');
    const spinner = root.querySelector('#authSpinner');

    toggleBtn.addEventListener('click', () => {
      isSignUp = !isSignUp;
      render();
    });

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      alertDiv.style.display = 'none';

      const email = root.querySelector('#authEmail').value.trim();
      const password = root.querySelector('#authPassword').value;
      const name = isSignUp ? root.querySelector('#authName').value.trim() : '';
      const confirmPassword = isSignUp ? root.querySelector('#authConfirmPassword').value : '';

      // Validation
      if (!email || !password) {
        showError('Please fill in all required fields.');
        return;
      }

      if (isSignUp) {
        if (!name) {
          showError('Please enter your full name.');
          return;
        }
        if (password.length < 8) {
          showError('Password must be at least 8 characters long.');
          return;
        }
        if (password !== confirmPassword) {
          showError('Passwords do not match.');
          return;
        }
        if (!root.querySelector('#consentCore').checked) {
          showError('Please agree to the first item: without storing your details the service cannot work.');
          return;
        }
      }

      submitBtn.disabled = true;
      spinner.style.display = 'inline-block';

      try {
        const endpoint = isSignUp ? '/api/auth/signup' : '/api/auth/login';
        const payload = isSignUp ? {
          email, password, name,
          consents: {
            core_service: true,
            ai_processing: root.querySelector('#consentAi').checked,
            reminders: root.querySelector('#consentReminders').checked,
            research: root.querySelector('#consentResearch').checked,
          },
        } : { email, password };

        const resp = await postJSON(endpoint, payload, { silent: true, throwOnError: true });

        if (resp && resp.access_token && resp.user) {
          setAuthSession(resp.access_token, resp.user);
          state.userId = resp.user.id;
          toast.success(isSignUp ? 'Account created successfully!' : `Welcome back, ${resp.user.name || 'User'}!`);
          
          if (typeof onAuthenticated === 'function') {
            onAuthenticated(resp.user);
          }
        } else {
          showError('Authentication failed. Please check your credentials.');
        }
      } catch (err) {
        showError(friendlyAuthError(err));
      } finally {
        submitBtn.disabled = false;
        spinner.style.display = 'none';
      }
    });

    function showError(msg) {
      alertDiv.textContent = msg;
      alertDiv.style.display = 'block';
    }
  }

  render();
}


/**
 * A sentence a user can act on. The raw response body used to be shown,
 * e.g. {"detail":"Invalid email or password"}, or a localhost URL.
 */
function friendlyAuthError(err) {
  let detail = err && (err.detail ?? err.message);
  if (typeof detail === 'string') {
    try { detail = JSON.parse(detail).detail ?? detail; } catch { /* plain text */ }
  }
  if (Array.isArray(detail)) {
    detail = detail.map((d) => d.msg || '').filter(Boolean).join(' ');
  }
  if (err && err.status === 429) return 'Too many attempts. Please wait a few minutes and try again.';
  if (typeof detail !== 'string' || !detail.trim() || detail.trim().startsWith('<')) {
    return 'We could not sign you in just now. Please check your connection and try again.';
  }
  return detail;
}

/**
 * Shared application state for AI Dietitian.
 * All step modules import and mutate this single object.
 */
import { getUserId } from './session.js';

export const state = {
  step: 0,
  // Per-browser anonymous id (UUID in localStorage) — no longer a shared
  // 'demo-user', so concurrent users don't overwrite each other's data.
  userId: getUserId(),
  healthProfile: {},
  preferenceProfile: {},
  nutrientResponse: null,
  mealPlanResponse: null,
  mealPlanAttempted: false,
  groceryResponse: null,
  chatMessages: [],
  analyticsResponse: null,
  reportResponse: null,
  labsForProfile: null,
  inferredConditions: [],
  ttsEnabled: false,
  coachLanguageCode: '',
};

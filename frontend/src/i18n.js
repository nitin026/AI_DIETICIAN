/**
 * i18n.js
 * =======
 *
 * English / Hindi interface strings.
 *
 * Scope is deliberate: this translates the *interface* — labels, buttons,
 * headings, help text. It does NOT translate meal plans or coach replies,
 * which are generated server-side and already have their own language
 * handling in `backend/services/language_service.py`.
 *
 * Conventions for the Hindi copy:
 *   - Devanagari, addressing the user as आप.
 *   - Clinical and nutrition terms that Indian patients actually use in
 *     English stay in English ("protein", "BP", "calories"). Translating
 *     these into rare Sanskritised Hindi makes the app harder to read, not
 *     easier — a Hindi speaker reads "प्रोटीन", not "प्रथिन".
 *   - Food names use the household term: दाल, रोटी, सब्ज़ी, दही.
 *
 * Usage:
 *     import { t, getUILanguage, setUILanguage } from './i18n.js';
 *     el.textContent = t('profile.title');
 */

const STORAGE_KEY = 'aiDietitian.uiLang';

export const UI_LANGUAGES = [
  { code: 'en', label: 'English', short: 'EN' },
  { code: 'hi', label: 'हिंदी', short: 'हि' },
];

export function getUILanguage() {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored) return stored;
    // First visit: follow the browser, since a device set to Hindi is a
    // strong signal about the reader.
    const nav = (navigator.language || 'en').toLowerCase();
    return nav.startsWith('hi') ? 'hi' : 'en';
  } catch {
    return 'en';
  }
}

export function setUILanguage(code) {
  try {
    localStorage.setItem(STORAGE_KEY, code);
  } catch { /* private mode */ }
  document.documentElement.setAttribute('lang', code);
  document.dispatchEvent(new CustomEvent('uilanguagechange', { detail: { code } }));
}

const STRINGS = {
  en: {
    'app.title': 'AI Dietitian',
    'app.subtitle': 'Personalised nutrition guidance · ICMR-NIN 2020 · Clinical RAG',
    'app.disclaimer':
      'This tool gives AI-generated nutrition guidance for information only. It is not a '
      + 'substitute for medical advice, diagnosis or treatment. Always consult a qualified '
      + 'doctor or registered dietitian.',

    'nav.dashboard': 'Dashboard',
    'nav.profile': 'Health Profile',
    'nav.preferences': 'Food Preferences',
    'nav.nutrients': 'Nutrient Analysis',
    'nav.mealplan': 'Meal Plan',
    'nav.grocery': 'Grocery List',
    'nav.chat': 'AI Coach',
    'nav.adherence': 'Daily Tracker',
    'nav.insights': 'Health Insights',
    'nav.communications': 'Reminders',
    'nav.doctor': 'Doctor View',
    'nav.observability': 'System Health',
    'nav.metabolic': 'Metabolic Lab',
    'nav.privacy': 'Privacy & data',
    'nav.logout': 'Logout',

    'wizard.profile': 'Profile',
    'wizard.preferences': 'Preferences',
    'wizard.nutrients': 'Nutrients',
    'wizard.mealplan': 'Meal Plan',
    'wizard.grocery': 'Grocery',

    'common.back': 'Back',
    'common.next': 'Next',
    'common.save': 'Save',
    'common.saveContinue': 'Save & Continue',
    'common.retry': 'Retry',
    'common.refresh': 'Refresh',
    'common.loading': 'Loading…',
    'common.optional': 'optional',
    'common.speakOrType': 'Speak or type',
    'common.commaSeparated': 'separate with commas',
    'common.showDetails': 'How was this calculated?',
    'common.hideDetails': 'Hide calculation',
    'common.perDay': 'per day',
    'common.upperLimit': 'upper limit',
    'meal.substituted': 'Swapped to fit your budget:',
    'meal.showMethod': 'Show method',
    'meal.loadingMethod': 'Writing the steps…',
    'meal.methodUnavailable': 'Cooking steps could not be generated right now.',
    'common.safetyNote': 'Safety note',
    'common.cappedAtUL': 'Capped at the tolerable upper intake level',

    'profile.title': 'Health Profile',
    'profile.description':
      'Your body details decide every nutrient target that follows. Nothing here leaves your browser except to compute your plan.',
    'profile.age': 'Age',
    'profile.gender': 'Gender',
    'profile.male': 'Male',
    'profile.female': 'Female',
    'profile.other': 'Other',
    'profile.occupation': 'Occupation',
    'profile.height': 'Height (cm)',
    'profile.weight': 'Weight (kg)',
    'profile.activity': 'Activity Level',
    'profile.activity.sedentary': 'Mostly sitting (desk job)',
    'profile.activity.light': 'Light activity (1–3 days/week)',
    'profile.activity.moderate': 'Moderate (3–5 days/week)',
    'profile.activity.very': 'Very active (6–7 days/week)',
    'profile.activity.extra': 'Heavy physical work',
    'profile.conditions': 'Health Conditions',
    'profile.otherConditions': 'Other conditions',
    'profile.medications': 'Medicines you take',
    'profile.lifestyle': 'Lifestyle',
    'profile.smoking': 'Smoking',
    'profile.alcohol': 'Alcohol',
    'profile.tobacco': 'Tobacco / Gutka',
    'profile.never': 'Never',
    'profile.monthly': 'Monthly',
    'profile.weekly': 'Weekly',
    'profile.daily': 'Daily',
    'profile.lifeStage': 'Life Stage',
    'profile.pregnant': 'Pregnant',
    'profile.lactating': 'Breastfeeding',
    'profile.bmrEquation': 'Calculation method',
    'profile.labUpload': 'Lab Report',
    'profile.labUploadHelp': 'Upload a blood test report to fill conditions automatically.',
    'profile.extract': 'Read Report',

    'prefs.title': 'Food Preferences & Pantry',
    'prefs.description':
      'Tell us what you eat, what you avoid, and what is already in your kitchen. Tap the mic on any box to speak instead of typing.',
    'prefs.dietType': 'Diet Type',
    'prefs.veg': 'Vegetarian',
    'prefs.egg': 'Eggetarian',
    'prefs.nonveg': 'Non-Vegetarian',
    'prefs.vegan': 'Vegan',
    'prefs.cuisine': 'Regional Cuisine',
    'prefs.customCuisine': 'Which cuisine?',
    'prefs.skill': 'Cooking Skill',
    'prefs.beginner': 'Beginner',
    'prefs.intermediate': 'Comfortable',
    'prefs.advanced': 'Experienced',
    'prefs.budget': 'Daily Food Budget',
    'prefs.budget.low': 'Economical (₹100–200/day)',
    'prefs.budget.medium': 'Moderate (₹200–400/day)',
    'prefs.budget.high': 'Comfortable (₹400+/day)',
    'prefs.likes': 'Foods you like',
    'prefs.likesPlaceholder': 'e.g. Paneer, Oats, Palak, Apple',
    'prefs.dislikes': 'Foods you dislike',
    'prefs.dislikesPlaceholder': 'e.g. Karela, Bhindi',
    'prefs.allergies': 'Allergies',
    'prefs.allergiesPlaceholder': 'e.g. Peanuts, Gluten, Lactose',
    'prefs.pantry': 'Already in your kitchen',
    'prefs.pantryPlaceholder': 'e.g. Rice, Atta, Moong Dal, Sarson oil',
    'prefs.analyse': 'Save & Analyse Nutrients',


    'common.offline': 'You are offline. Anything you submit now will not be sent; please try again when you are back online.',
    'common.skipToContent': 'Skip to main content',
    'profile.reading': 'Reading your report…',

    /* ── Insights ─────────────────────────────────────────────── */
    'insights.title': 'Health Insights',
    'insights.description': 'Analysis of your nutrient targets, adherence patterns and what to work on next.',
    'insights.healthScore': 'Health score',
    'insights.adherenceRisk': 'Adherence risk',
    'insights.personalised': 'Personalised insights',
    'insights.needProfile': 'Fill in your details first',
    'insights.needProfileBody': 'Insights are built from your own targets, so we need your age, weight and health details before we can analyse anything.',
    'insights.goToProfile': 'Go to my details',
    'insights.noneYet': 'Nothing to analyse yet',
    'insights.noneYetBody': 'Log a few days of meals and we can start spotting patterns — which nutrients you fall short on, and which meals you actually stick to.',
    'insights.logAdherence': 'Log my meals',

    'nutrients.title': 'Your Nutrient Targets',
    'nutrients.description':
      'Every number below is calculated from your own body weight, energy needs and diet — not from a fixed table.',
    'nutrients.calculating': 'Calculating your targets…',
    'nutrients.calories': 'Calories',
    'nutrients.protein': 'Protein',
    'nutrients.carbs': 'Carbohydrate',
    'nutrients.fat': 'Fat',
    'nutrients.fiber': 'Fibre',
    'nutrients.water': 'Water',
    'nutrients.bmr': 'BMR',
    'nutrients.bmi': 'BMI',
    'nutrients.vitamins': 'Vitamins',
    'nutrients.minerals': 'Minerals',
    'nutrients.electrolytes': 'Electrolytes',
    'nutrients.fats': 'Essential Fats',
    'nutrients.howCalculated': 'How your numbers were calculated',
    'nutrients.method': 'Method',
    'nutrients.formula': 'Formula',
    'nutrients.source': 'Source',
    'nutrients.appliedAdjustments': 'Adjustments applied to you',
    'nutrients.removedTitle': 'Nutrients we deliberately do not show',
    'nutrients.removedIntro':
      'These have no published way to calculate them from a person’s body details, so showing a number would be guesswork.',
    'nutrients.carbQuality': 'Carbohydrate Quality',
    'nutrients.generatePlan': 'Generate 7-Day Meal Plan',
    'nutrients.deficiencyRisks': 'Watch out for these',
    'nutrients.diseaseNotes': 'Adjustments for your conditions',
    'nutrients.medNotes': 'Medicine & food interactions',
    'nutrients.lifestyleNotes': 'Lifestyle notes',
    'nutrients.commentary': 'Dietitian commentary',
    'nutrients.references': 'ICMR-NIN references',

    'chat.title': 'AI Nutrition Coach',
    'chat.description':
      'Ask anything about your plan, ingredients or health. Speak or type, in English or Hindi.',
    'chat.placeholder': 'Ask your coach anything…',
    'chat.send': 'Send',
    'chat.listening': 'Listening…',
    'chat.speaking': 'Speaking…',
    'chat.thinking': 'Coach is thinking…',
    'chat.autoSpeak': 'Read replies aloud',
    'chat.handsFree': 'Hands-free mode',
    'chat.handsFreeOn': 'Hands-free is on — speak, pause, and I will reply',
    'chat.readLast': 'Read last reply',
    'chat.stop': 'Stop',
    'chat.language': 'Language',
    'chat.quickQuestions': 'Quick questions',
    'chat.greeting':
      'Namaste! I am your AI nutrition coach. Ask me about your meal plan, swapping an ingredient, or what your nutrient targets mean.',

    'method.energy_scaled': 'Scaled to your energy needs',
    'method.weight_scaled': 'Scaled to your body weight',
    'method.protein_coupled': 'Linked to your protein intake',
    'method.pufa_coupled': 'Linked to your healthy-fat intake',
    'method.sodium_coupled': 'Linked to your sodium limit',
    'method.calcium_coupled': 'Linked to your calcium target',
    'method.factorial': 'Losses ÷ absorption (factorial)',
    'method.population_fixed': 'Population value (not body-scaled)',
    // ── Shared states ──────────────────────────────────────────────
    'error.generic': 'Something went wrong',
    'error.offline': 'Cannot reach the server',
    'error.offlineHint': 'Check your internet connection and try again.',
    'common.done': 'Done',
    'common.cancel': 'Cancel',
    'common.close': 'Close',
    'common.all': 'All',
    'common.today': 'Today',
    'common.print': 'Print',
    'common.download': 'Download',
    'common.copy': 'Copy',
    'common.copied': 'Copied',
    'common.generate': 'Generate',
    'common.regenerate': 'Regenerate',
    'common.total': 'Total',
    'common.perWeek': 'per week',

    // ── Meal plan ──────────────────────────────────────────────────
    'meal.title': 'Your 7-Day Meal Plan',
    'meal.description': 'Seven days of Indian meals built around your targets, your kitchen and your budget.',
    'meal.generate': 'Generate my meal plan',
    'meal.generating': 'Building your week',
    'meal.generatingHint': 'This takes about a minute. Each day is checked against your nutrient targets.',
    'meal.empty': 'No meal plan yet',
    'meal.emptyBody': 'Generate a plan and your week of meals will appear here.',
    'meal.breakfast': 'Breakfast',
    'meal.midMorning': 'Mid-morning snack',
    'meal.lunch': 'Lunch',
    'meal.eveningSnack': 'Evening snack',
    'meal.dinner': 'Dinner',
    'meal.ingredients': 'Ingredients',
    'meal.method': 'How to make it',
    'meal.prepTime': 'Prep time',
    'meal.cost': 'Cost',
    'meal.video': 'Watch recipe',
    'meal.dayTotal': 'Day total',
    'meal.vsTarget': 'against your target',
    'meal.feedback': 'How was this meal?',
    'meal.feedbackSent': 'Thanks — this shapes your next plan.',
    'meal.swap': 'Suggest something else',

    // ── Grocery ────────────────────────────────────────────────────
    'grocery.title': 'Grocery List',
    'grocery.description': 'Everything you need for the week, grouped the way a kirana shop is laid out.',
    'grocery.generate': 'Build my grocery list',
    'grocery.total': 'Estimated total',
    'grocery.perDay': 'per day',
    'grocery.withinBudget': 'Within budget',
    'grocery.overBudget': 'Over budget by',
    'grocery.haveIt': 'Already have it',
    'grocery.toBuy': 'To buy',
    'grocery.empty': 'No grocery list yet',
    'grocery.emptyBody': 'Generate your meal plan first, then build the list from it.',
    'grocery.tips': 'Shopping tips',
    'grocery.priceNote': 'Prices are rough estimates and vary by city, season and shop.',
    'grocery.copyList': 'Copy list',

    // ── Adherence ──────────────────────────────────────────────────
    'adh.title': 'Daily Tracking',
    'adh.description': 'Log what you actually ate. Honest logs make the coaching useful.',
    'adh.logToday': "Log today",
    'adh.date': 'Date',
    'adh.mealType': 'Meal',
    'adh.status': 'Did you eat it?',
    'adh.completed': 'Ate it all',
    'adh.partial': 'Ate some',
    'adh.skipped': 'Skipped',
    'adh.water': 'Water',
    'adh.sleep': 'Sleep',
    'adh.weight': 'Weight',
    'adh.mood': 'How do you feel?',
    'adh.digestion': 'Digestion',
    'adh.notes': 'Anything else?',
    'adh.save': 'Save log',
    'adh.saved': 'Saved',
    'adh.history': 'Your history',
    'adh.streak': 'Day streak',
    'adh.avgScore': 'Average score',
    'adh.logged': 'Days logged',
    'adh.empty': 'Nothing logged yet',
    'adh.emptyBody': 'Save your first entry above and your progress chart will appear here.',
    'adh.glasses': 'glasses',

    // ── Communications ─────────────────────────────────────────────
    'comm.title': 'Reminders & Messages',
    'comm.description': 'Send meal and hydration reminders over WhatsApp or SMS.',
    'comm.send': 'Send reminder',
    'comm.history': 'Message history',
    'comm.provider': 'Provider status',
    'comm.empty': 'No messages sent yet',
    'comm.emptyBody': 'Send your first reminder and it will be listed here.',

    // ── Doctor ─────────────────────────────────────────────────────
    'doc.title': 'Doctor View',
    'doc.description': 'A clinical summary you can show your doctor or dietitian.',
    'doc.empty': 'No clinical data yet',
    'doc.emptyBody': 'Complete your profile and nutrient targets first.',
    'doc.printSummary': 'Print summary',

    // ── Observability ──────────────────────────────────────────────
    'obs.title': 'System Health',
    'obs.description': 'Model, retrieval and request diagnostics.',
    'obs.empty': 'No telemetry yet',
    'obs.emptyBody': 'Diagnostics appear once the app has served some requests.',
  },

  hi: {
    'app.title': 'AI डाइटीशियन',
    'app.subtitle': 'व्यक्तिगत पोषण मार्गदर्शन · ICMR-NIN 2020 · क्लिनिकल RAG',
    'app.disclaimer':
      'यह टूल केवल जानकारी के लिए AI-आधारित पोषण सलाह देता है। यह डॉक्टरी सलाह, निदान या '
      + 'इलाज का विकल्प नहीं है। हमेशा योग्य डॉक्टर या रजिस्टर्ड डाइटीशियन से सलाह लें।',

    'nav.dashboard': 'डैशबोर्ड',
    'nav.profile': 'स्वास्थ्य प्रोफ़ाइल',
    'nav.preferences': 'खाने की पसंद',
    'nav.nutrients': 'पोषक तत्व विश्लेषण',
    'nav.mealplan': 'भोजन योजना',
    'nav.grocery': 'सामान की सूची',
    'nav.chat': 'AI कोच',
    'nav.adherence': 'रोज़ का रिकॉर्ड',
    'nav.insights': 'सेहत की जानकारी',
    'nav.communications': 'रिमाइंडर',
    'nav.doctor': 'डॉक्टर व्यू',
    'nav.observability': 'सिस्टम स्थिति',
    'nav.metabolic': 'मेटाबोलिक लैब',
    'nav.privacy': 'गोपनीयता और डेटा',
    'nav.logout': 'लॉग आउट',

    'wizard.profile': 'प्रोफ़ाइल',
    'wizard.preferences': 'पसंद',
    'wizard.nutrients': 'पोषक तत्व',
    'wizard.mealplan': 'भोजन योजना',
    'wizard.grocery': 'सामान',

    'common.back': 'वापस',
    'common.next': 'आगे',
    'common.save': 'सेव करें',
    'common.saveContinue': 'सेव करें और आगे बढ़ें',
    'common.retry': 'फिर कोशिश करें',
    'common.refresh': 'दोबारा लोड करें',
    'common.loading': 'लोड हो रहा है…',
    'common.optional': 'ज़रूरी नहीं',
    'common.speakOrType': 'बोलें या टाइप करें',
    'common.commaSeparated': 'कॉमा से अलग करें',
    'common.showDetails': 'यह कैसे निकाला गया?',
    'common.hideDetails': 'गणना छिपाएँ',
    'common.perDay': 'रोज़',
    'common.upperLimit': 'अधिकतम सीमा',
    'meal.substituted': 'आपके बजट के अनुसार बदला गया:',
    'meal.showMethod': 'विधि दिखाएँ',
    'meal.loadingMethod': 'विधि लिखी जा रही है…',
    'meal.methodUnavailable': 'अभी विधि तैयार नहीं हो सकी।',
    'common.safetyNote': 'सुरक्षा सूचना',
    'common.cappedAtUL': 'सुरक्षित ऊपरी सीमा पर सीमित',

    'profile.title': 'स्वास्थ्य प्रोफ़ाइल',
    'profile.description':
      'आपके शरीर की जानकारी से ही आगे के सारे पोषण लक्ष्य तय होते हैं। यह जानकारी सिर्फ़ आपकी योजना बनाने के लिए इस्तेमाल होती है।',
    'profile.age': 'उम्र',
    'profile.gender': 'लिंग',
    'profile.male': 'पुरुष',
    'profile.female': 'महिला',
    'profile.other': 'अन्य',
    'profile.occupation': 'काम / पेशा',
    'profile.height': 'लंबाई (सेमी)',
    'profile.weight': 'वज़न (किग्रा)',
    'profile.activity': 'शारीरिक गतिविधि',
    'profile.activity.sedentary': 'ज़्यादातर बैठे रहना (ऑफ़िस का काम)',
    'profile.activity.light': 'हल्की क़सरत (हफ़्ते में 1–3 दिन)',
    'profile.activity.moderate': 'मध्यम (हफ़्ते में 3–5 दिन)',
    'profile.activity.very': 'बहुत सक्रिय (हफ़्ते में 6–7 दिन)',
    'profile.activity.extra': 'भारी शारीरिक मेहनत',
    'profile.conditions': 'स्वास्थ्य समस्याएँ',
    'profile.otherConditions': 'अन्य समस्याएँ',
    'profile.medications': 'आप जो दवाइयाँ लेते हैं',
    'profile.lifestyle': 'जीवनशैली',
    'profile.smoking': 'धूम्रपान',
    'profile.alcohol': 'शराब',
    'profile.tobacco': 'तंबाकू / गुटखा',
    'profile.never': 'कभी नहीं',
    'profile.monthly': 'महीने में',
    'profile.weekly': 'हफ़्ते में',
    'profile.daily': 'रोज़',
    'profile.lifeStage': 'जीवन अवस्था',
    'profile.pregnant': 'गर्भवती',
    'profile.lactating': 'स्तनपान करा रही हैं',
    'profile.bmrEquation': 'गणना विधि',
    'profile.labUpload': 'लैब रिपोर्ट',
    'profile.labUploadHelp': 'ब्लड टेस्ट रिपोर्ट अपलोड करें, समस्याएँ अपने आप भर जाएँगी।',
    'profile.extract': 'रिपोर्ट पढ़ें',

    'prefs.title': 'खाने की पसंद और रसोई',
    'prefs.description':
      'बताइए आप क्या खाते हैं, क्या नहीं खाते, और रसोई में क्या पहले से है। टाइप करने के बजाय किसी भी बॉक्स पर माइक दबाकर बोल सकते हैं।',
    'prefs.dietType': 'आहार का प्रकार',
    'prefs.veg': 'शाकाहारी',
    'prefs.egg': 'अंडा खाने वाले',
    'prefs.nonveg': 'मांसाहारी',
    'prefs.vegan': 'वीगन (दूध भी नहीं)',
    'prefs.cuisine': 'क्षेत्रीय खानपान',
    'prefs.customCuisine': 'कौन सा खानपान?',
    'prefs.skill': 'खाना बनाने का अनुभव',
    'prefs.beginner': 'शुरुआती',
    'prefs.intermediate': 'ठीक-ठाक',
    'prefs.advanced': 'अनुभवी',
    'prefs.budget': 'रोज़ का खाने का बजट',
    'prefs.budget.low': 'किफ़ायती (₹100–200 रोज़)',
    'prefs.budget.medium': 'मध्यम (₹200–400 रोज़)',
    'prefs.budget.high': 'खुला (₹400+ रोज़)',
    'prefs.likes': 'जो चीज़ें आपको पसंद हैं',
    'prefs.likesPlaceholder': 'जैसे पनीर, ओट्स, पालक, सेब',
    'prefs.dislikes': 'जो चीज़ें पसंद नहीं हैं',
    'prefs.dislikesPlaceholder': 'जैसे करेला, भिंडी',
    'prefs.allergies': 'एलर्जी',
    'prefs.allergiesPlaceholder': 'जैसे मूंगफली, गेहूँ, दूध',
    'prefs.pantry': 'रसोई में पहले से मौजूद सामान',
    'prefs.pantryPlaceholder': 'जैसे चावल, आटा, मूंग दाल, सरसों तेल',
    'prefs.analyse': 'सेव करें और पोषण देखें',


    'common.offline': 'आप ऑफ़लाइन हैं। अभी भेजा गया कुछ भी नहीं जाएगा; इंटरनेट वापस आने पर दोबारा कोशिश करें।',
    'common.skipToContent': 'मुख्य सामग्री पर जाएँ',
    'profile.reading': 'आपकी रिपोर्ट पढ़ी जा रही है…',

    /* ── Insights ─────────────────────────────────────────────── */
    'insights.title': 'स्वास्थ्य विश्लेषण',
    'insights.description': 'आपके पोषण लक्ष्य, उन्हें कितना पूरा किया, और आगे किस पर ध्यान देना है।',
    'insights.healthScore': 'स्वास्थ्य स्कोर',
    'insights.adherenceRisk': 'पालन जोखिम',
    'insights.personalised': 'आपके लिए सुझाव',
    'insights.needProfile': 'पहले अपनी जानकारी भरें',
    'insights.needProfileBody': 'विश्लेषण आपके अपने लक्ष्यों से बनता है, इसलिए पहले आपकी उम्र, वज़न और स्वास्थ्य जानकारी चाहिए।',
    'insights.goToProfile': 'मेरी जानकारी भरें',
    'insights.noneYet': 'अभी विश्लेषण के लिए कुछ नहीं है',
    'insights.noneYetBody': 'कुछ दिन अपना खाना दर्ज करें, फिर हम पैटर्न बता पाएंगे — किन पोषक तत्वों की कमी रहती है, और कौन से भोजन आप वाकई अपनाते हैं।',
    'insights.logAdherence': 'मेरा खाना दर्ज करें',

    'nutrients.title': 'आपके पोषण लक्ष्य',
    'nutrients.description':
      'नीचे दिया हर आँकड़ा आपके अपने वज़न, ऊर्जा ज़रूरत और आहार से निकाला गया है — किसी बनी-बनाई तालिका से नहीं।',
    'nutrients.calculating': 'आपके लक्ष्य निकाले जा रहे हैं…',
    'nutrients.calories': 'कैलोरी',
    'nutrients.protein': 'प्रोटीन',
    'nutrients.carbs': 'कार्बोहाइड्रेट',
    'nutrients.fat': 'वसा',
    'nutrients.fiber': 'फ़ाइबर',
    'nutrients.water': 'पानी',
    'nutrients.bmr': 'BMR',
    'nutrients.bmi': 'BMI',
    'nutrients.vitamins': 'विटामिन',
    'nutrients.minerals': 'खनिज',
    'nutrients.electrolytes': 'इलेक्ट्रोलाइट',
    'nutrients.fats': 'ज़रूरी वसा',
    'nutrients.howCalculated': 'आपके आँकड़े कैसे निकाले गए',
    'nutrients.method': 'तरीक़ा',
    'nutrients.formula': 'सूत्र',
    'nutrients.source': 'स्रोत',
    'nutrients.appliedAdjustments': 'आपके लिए किए गए बदलाव',
    'nutrients.removedTitle': 'जो पोषक तत्व हम जानबूझकर नहीं दिखाते',
    'nutrients.removedIntro':
      'इनके लिए शरीर की जानकारी से गणना करने का कोई प्रकाशित तरीक़ा नहीं है, इसलिए कोई आँकड़ा दिखाना सिर्फ़ अंदाज़ा होगा।',
    'nutrients.carbQuality': 'कार्बोहाइड्रेट की गुणवत्ता',
    'nutrients.generatePlan': '7 दिन की भोजन योजना बनाएँ',
    'nutrients.deficiencyRisks': 'इन पर ध्यान दें',
    'nutrients.diseaseNotes': 'आपकी समस्याओं के लिए बदलाव',
    'nutrients.medNotes': 'दवा और खाने का तालमेल',
    'nutrients.lifestyleNotes': 'जीवनशैली से जुड़ी बातें',
    'nutrients.commentary': 'डाइटीशियन की टिप्पणी',
    'nutrients.references': 'ICMR-NIN संदर्भ',

    'chat.title': 'AI पोषण कोच',
    'chat.description':
      'अपनी योजना, सामग्री या सेहत के बारे में कुछ भी पूछें। हिंदी या अंग्रेज़ी में बोलें या टाइप करें।',
    'chat.placeholder': 'कोच से कुछ भी पूछें…',
    'chat.send': 'भेजें',
    'chat.listening': 'सुन रहे हैं…',
    'chat.speaking': 'बोल रहे हैं…',
    'chat.thinking': 'कोच सोच रहा है…',
    'chat.autoSpeak': 'जवाब बोलकर सुनाएँ',
    'chat.handsFree': 'बिना हाथ लगाए बात करें',
    'chat.handsFreeOn': 'हैंड्स-फ़्री चालू है — बोलिए, रुकिए, मैं जवाब दूँगा',
    'chat.readLast': 'पिछला जवाब सुनाएँ',
    'chat.stop': 'रोकें',
    'chat.language': 'भाषा',
    'chat.quickQuestions': 'झटपट सवाल',
    'chat.greeting':
      'नमस्ते! मैं आपका AI पोषण कोच हूँ। भोजन योजना, कोई सामग्री बदलने, या अपने पोषण लक्ष्यों के बारे में मुझसे पूछिए।',

    'method.energy_scaled': 'आपकी ऊर्जा ज़रूरत के हिसाब से',
    'method.weight_scaled': 'आपके वज़न के हिसाब से',
    'method.protein_coupled': 'आपके प्रोटीन सेवन से जुड़ा',
    'method.pufa_coupled': 'आपके अच्छे वसा सेवन से जुड़ा',
    'method.sodium_coupled': 'आपकी सोडियम सीमा से जुड़ा',
    'method.calcium_coupled': 'आपके कैल्शियम लक्ष्य से जुड़ा',
    'method.factorial': 'हानि ÷ अवशोषण (फ़ैक्टोरियल)',
    'method.population_fixed': 'सामान्य आबादी का मान (वज़न से नहीं जुड़ा)',
    // ── Shared states ──────────────────────────────────────────────
    'error.generic': 'कुछ गड़बड़ हो गई',
    'error.offline': 'सर्वर से संपर्क नहीं हो पा रहा',
    'error.offlineHint': 'अपना इंटरनेट कनेक्शन जाँचें और दोबारा कोशिश करें।',
    'common.done': 'हो गया',
    'common.cancel': 'रद्द करें',
    'common.close': 'बंद करें',
    'common.all': 'सभी',
    'common.today': 'आज',
    'common.print': 'प्रिंट करें',
    'common.download': 'डाउनलोड करें',
    'common.copy': 'कॉपी करें',
    'common.copied': 'कॉपी हो गया',
    'common.generate': 'बनाएँ',
    'common.regenerate': 'दोबारा बनाएँ',
    'common.total': 'कुल',
    'common.perWeek': 'प्रति सप्ताह',

    // ── Meal plan ──────────────────────────────────────────────────
    'meal.title': 'आपकी 7-दिन की भोजन योजना',
    'meal.description': 'आपके लक्ष्यों, आपकी रसोई और आपके बजट के अनुसार सात दिन का भारतीय भोजन।',
    'meal.generate': 'मेरी भोजन योजना बनाएँ',
    'meal.generating': 'आपका सप्ताह तैयार हो रहा है',
    'meal.generatingHint': 'इसमें लगभग एक मिनट लगता है। हर दिन आपके पोषक लक्ष्यों से मिलाया जाता है।',
    'meal.empty': 'अभी कोई भोजन योजना नहीं',
    'meal.emptyBody': 'योजना बनाएँ और आपके सप्ताह का भोजन यहाँ दिखेगा।',
    'meal.breakfast': 'नाश्ता',
    'meal.midMorning': 'दोपहर से पहले का नाश्ता',
    'meal.lunch': 'दोपहर का भोजन',
    'meal.eveningSnack': 'शाम का नाश्ता',
    'meal.dinner': 'रात का भोजन',
    'meal.ingredients': 'सामग्री',
    'meal.method': 'बनाने की विधि',
    'meal.prepTime': 'बनाने का समय',
    'meal.cost': 'खर्च',
    'meal.video': 'रेसिपी देखें',
    'meal.dayTotal': 'दिन का कुल',
    'meal.vsTarget': 'आपके लक्ष्य की तुलना में',
    'meal.feedback': 'यह भोजन कैसा लगा?',
    'meal.feedbackSent': 'धन्यवाद — इससे आपकी अगली योजना बेहतर बनेगी।',
    'meal.swap': 'कुछ और सुझाएँ',

    // ── Grocery ────────────────────────────────────────────────────
    'grocery.title': 'किराना सूची',
    'grocery.description': 'पूरे सप्ताह का सामान, वैसे ही समूहों में जैसे किराना दुकान में रखा होता है।',
    'grocery.generate': 'मेरी किराना सूची बनाएँ',
    'grocery.total': 'अनुमानित कुल',
    'grocery.perDay': 'प्रतिदिन',
    'grocery.withinBudget': 'बजट के अंदर',
    'grocery.overBudget': 'बजट से अधिक',
    'grocery.haveIt': 'पहले से है',
    'grocery.toBuy': 'खरीदना है',
    'grocery.empty': 'अभी कोई किराना सूची नहीं',
    'grocery.emptyBody': 'पहले भोजन योजना बनाएँ, फिर उससे सूची तैयार करें।',
    'grocery.tips': 'खरीदारी के सुझाव',
    'grocery.priceNote': 'कीमतें अनुमानित हैं और शहर, मौसम तथा दुकान के अनुसार बदलती हैं।',
    'grocery.copyList': 'सूची कॉपी करें',

    // ── Adherence ──────────────────────────────────────────────────
    'adh.title': 'रोज़ का रिकॉर्ड',
    'adh.description': 'आपने असल में क्या खाया, वही लिखें। सही जानकारी से ही सलाह काम की होती है।',
    'adh.logToday': 'आज का रिकॉर्ड',
    'adh.date': 'तारीख़',
    'adh.mealType': 'भोजन',
    'adh.status': 'क्या आपने खाया?',
    'adh.completed': 'पूरा खाया',
    'adh.partial': 'थोड़ा खाया',
    'adh.skipped': 'नहीं खाया',
    'adh.water': 'पानी',
    'adh.sleep': 'नींद',
    'adh.weight': 'वज़न',
    'adh.mood': 'कैसा महसूस हो रहा है?',
    'adh.digestion': 'पाचन',
    'adh.notes': 'और कुछ?',
    'adh.save': 'रिकॉर्ड सहेजें',
    'adh.saved': 'सहेज लिया',
    'adh.history': 'आपका रिकॉर्ड',
    'adh.streak': 'लगातार दिन',
    'adh.avgScore': 'औसत स्कोर',
    'adh.logged': 'दर्ज दिन',
    'adh.empty': 'अभी कुछ दर्ज नहीं',
    'adh.emptyBody': 'ऊपर पहला रिकॉर्ड सहेजें, फिर आपकी प्रगति यहाँ दिखेगी।',
    'adh.glasses': 'गिलास',

    // ── Communications ─────────────────────────────────────────────
    'comm.title': 'रिमाइंडर और संदेश',
    'comm.description': 'व्हाट्सएप या एसएमएस पर भोजन और पानी के रिमाइंडर भेजें।',
    'comm.send': 'रिमाइंडर भेजें',
    'comm.history': 'संदेश इतिहास',
    'comm.provider': 'प्रोवाइडर स्थिति',
    'comm.empty': 'अभी कोई संदेश नहीं भेजा',
    'comm.emptyBody': 'पहला रिमाइंडर भेजें, वह यहाँ दिखेगा।',

    // ── Doctor ─────────────────────────────────────────────────────
    'doc.title': 'डॉक्टर के लिए',
    'doc.description': 'एक क्लिनिकल सारांश जो आप अपने डॉक्टर या आहार विशेषज्ञ को दिखा सकते हैं।',
    'doc.empty': 'अभी कोई क्लिनिकल डेटा नहीं',
    'doc.emptyBody': 'पहले अपनी प्रोफ़ाइल और पोषक लक्ष्य पूरे करें।',
    'doc.printSummary': 'सारांश प्रिंट करें',

    // ── Observability ──────────────────────────────────────────────
    'obs.title': 'सिस्टम स्थिति',
    'obs.description': 'मॉडल, रिट्रीवल और रिक्वेस्ट डायग्नोस्टिक्स।',
    'obs.empty': 'अभी कोई टेलीमेट्री नहीं',
    'obs.emptyBody': 'ऐप के कुछ रिक्वेस्ट संभालने पर डायग्नोस्टिक्स दिखेंगे।',
  },
};

/**
 * Look up a string in the active UI language.
 * Falls back to English, then to the key itself, so a missing translation
 * degrades to readable English rather than to a blank element.
 */
export function t(key, fallback) {
  const lang = getUILanguage();
  return (
    (STRINGS[lang] && STRINGS[lang][key]) ||
    STRINGS.en[key] ||
    fallback ||
    key
  );
}

/** Render the EN / हिंदी toggle. Changing it re-renders the current step. */
export function renderLanguageToggle(onChange) {
  const current = getUILanguage();
  const wrap = document.createElement('div');
  wrap.className = 'ui-lang-toggle';
  wrap.setAttribute('role', 'radiogroup');
  wrap.setAttribute('aria-label', 'Interface language');
  wrap.innerHTML = UI_LANGUAGES.map((l) => `
    <button type="button" role="radio" aria-checked="${l.code === current}"
            class="ui-lang-btn${l.code === current ? ' active' : ''}"
            data-code="${l.code}">${l.label}</button>
  `).join('');

  wrap.querySelectorAll('.ui-lang-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (btn.dataset.code === getUILanguage()) return;
      setUILanguage(btn.dataset.code);
      if (typeof onChange === 'function') onChange(btn.dataset.code);
    });
  });
  return wrap;
}

/** Format a number as Indian rupees using the Indian digit grouping (1,23,456). */
export function formatINR(value, { decimals = 0 } = {}) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '₹0';
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(num);
}

/** Indian digit grouping for plain numbers (lakh / crore style). */
export function formatIndianNumber(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '0';
  return new Intl.NumberFormat('en-IN').format(num);
}

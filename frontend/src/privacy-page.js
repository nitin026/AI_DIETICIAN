// Language switch for privacy.html. A separate file because the
// Content-Security-Policy allows no inline script.
  (function () {
    var buttons = document.querySelectorAll('.lang-switch button');
    function show(lang) {
      document.getElementById('notice-en').hidden = lang !== 'en';
      document.getElementById('notice-hi').hidden = lang !== 'hi';
      document.documentElement.lang = lang;
      buttons.forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.lang === lang)); });
    }
    buttons.forEach(function (b) { b.addEventListener('click', function () { show(b.dataset.lang); }); });
    try {
      var saved = localStorage.getItem('aiDietitian.uiLang');
      if (saved === 'hi' || /^hi\b/.test(navigator.language || '')) show('hi');
    } catch (e) { /* storage blocked: stay in English */ }
  })();

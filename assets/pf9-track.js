/* PF9 store click tracking for pages that don't have their own event code
   (SHOWJUDGR page, sandboxes). Sends GA4 events through gtag(), which the
   head snippet mirrors into PostHog. No personal data is sent. */
(function () {
  function send(name, params) {
    try { if (typeof window.gtag === 'function') window.gtag('event', name, params || {}); } catch (e) {}
  }
  var page = location.pathname.replace(/^\/+|\.html$/g, '') || 'home';

  // Carry campaign tags (utm_*) onto the SHOWJUDGR sign-up links, so a
  // trial that starts from an outreach email can be traced back to it.
  var utm = [];
  new URLSearchParams(location.search).forEach(function (v, k) {
    if (/^utm_(source|medium|campaign|content|term)$/.test(k)) utm.push(encodeURIComponent(k) + '=' + encodeURIComponent(v));
  });

  function ready(fn) { if (document.readyState !== 'loading') fn(); else document.addEventListener('DOMContentLoaded', fn); }
  ready(function () {
    var links = document.querySelectorAll('a[href]');
    for (var i = 0; i < links.length; i++) {
      var a = links[i];
      var href = a.getAttribute('href');
      if (utm.length && href.indexOf('showjudgr.plainspokenfoundrynine.com/auth/register') !== -1) {
        a.setAttribute('href', href + (href.indexOf('?') === -1 ? '?' : '&') + utm.join('&'));
      }
    }
    document.addEventListener('click', function (ev) {
      var a = ev.target && ev.target.closest ? ev.target.closest('a[href]') : null;
      if (!a) return;
      var href = a.getAttribute('href');
      var where = a.id || (a.closest('section') && a.closest('section').id) || 'page';
      var m;
      if (href.indexOf('showjudgr.plainspokenfoundrynine.com/auth/register') !== -1) {
        send('trial_click', { product: 'SHOWJUDGR', source_page: page, placement: where });
      } else if ((m = href.match(/[?&]product=([A-Za-z_]+)/))) {
        send('trial_click', { product: m[1], source_page: page, placement: where });
      } else if ((m = href.match(/([a-z]+)-sandbox-app\.html/))) {
        send('sandbox_open', { app: m[1].toUpperCase(), source_page: page, placement: where });
      } else if ((m = href.match(/([a-z]+)-sandbox\.html/))) {
        send('sandbox_click', { app: m[1].toUpperCase(), source_page: page });
      } else if (href.indexOf('mailto:') === 0) {
        send('support_email_click', { source_page: page });
      } else if (href === '#demo-video' || /youtu\.?be/.test(href)) {
        send('demo_click', { source_page: page });
      }
    }, true);
  });
})();

// Runs before React hydration so there is never a flash of the wrong skin.
//
// The Oblivion shell owns the theme. Word has no toggle of its own and
// persists nothing: boot mode rides the frame URL as `?theme=dark|light`, and
// after that the shell pushes `oblivion:theme` over postMessage. Unframed
// (standalone) we read the OS preference exactly once — no live listener.
//
// Applying means `.dark`/`.light` on <html> plus `data-theme` (components read
// both) and `color-scheme` for native form controls and scrollbars.
//
// Origin allow-list: any loopback origin, because the packaged Electron shell
// serves itself on an ephemeral port, plus NEXT_PUBLIC_OBLIVION_SHELL_ORIGINS
// for the cloud Face.
const shellOrigins = (process.env.NEXT_PUBLIC_OBLIVION_SHELL_ORIGINS || '')
  .split(',')
  .map((origin) => origin.trim())
  .filter(Boolean)

export const themeScript = `
(function () {
  var TRUSTED = ${JSON.stringify(shellOrigins)};
  var LOOPBACK = /^https?:\\/\\/(localhost|127\\.0\\.0\\.1)(:\\d+)?$/;
  var root = document.documentElement;
  function apply(mode) {
    if (mode !== 'light' && mode !== 'dark') { return; }
    root.classList.remove('light', 'dark');
    root.classList.add(mode);
    root.setAttribute('data-theme', mode);
    root.style.colorScheme = mode;
  }
  function fromUrl() {
    try {
      var value = new URLSearchParams(location.search).get('theme');
      return value === 'dark' || value === 'light' ? value : null;
    } catch (error) { return null; }
  }
  function fromSystem() {
    try {
      return matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    } catch (error) { return 'light'; }
  }
  apply(fromUrl() || fromSystem());
  if (window.parent === window) { return; }
  addEventListener('message', function (event) {
    if (!event.data || event.data.type !== 'oblivion:theme') { return; }
    if (TRUSTED.indexOf(event.origin) === -1 && !LOOPBACK.test(event.origin)) { return; }
    apply(event.data.theme);
  });
  // Body awareness: report interactions up to the Oblivion shell so the Brain
  // can feel activity inside this organ. The Face allowlists our origin on
  // receive; payload is on-screen labels only — never input values. Contract:
  // {type:'oblivion:activity', action, label} (consumed centrally by the
  // shell's _core/onscreen_agent/recent-activity.js).
  function activityLabel(el) {
    if (!el) { return ''; }
    var img = el.querySelector && el.querySelector('img');
    var url = (el.getAttribute && el.getAttribute('href')) || (img && img.getAttribute('src')) || '';
    var base = String(url).split(/[?#]/)[0].split('/').filter(Boolean).pop() || '';
    return String(
      el.getAttribute('aria-label') || el.getAttribute('title') ||
      (el.textContent || '').replace(/\\s+/g, ' ').trim() ||
      (img && img.getAttribute('alt')) || base || ''
    ).slice(0, 80);
  }
  function postActivity(action, label) {
    if (!label) { return; }
    try { window.parent.postMessage({ type: 'oblivion:activity', action: action, label: label }, '*'); } catch (error) {}
  }
  document.addEventListener('click', function (event) {
    var el = event.target && event.target.closest &&
      event.target.closest('button, a, summary, [role="button"], [role="tab"], [role="menuitem"], [role="option"]');
    if (el) { postActivity('clicked', activityLabel(el)); }
  }, true);
  document.addEventListener('play', function (event) {
    var el = event.target;
    if (el && (el.tagName === 'VIDEO' || el.tagName === 'AUDIO')) {
      var src = String(el.currentSrc || el.getAttribute('src') || '').split(/[?#]/)[0];
      postActivity('played', el.getAttribute('aria-label') || el.getAttribute('title') || src.split('/').filter(Boolean).pop() || '');
    }
  }, true);
  // Boot race: the shell may have posted before this document existed.
  // Announce and let it answer. Target "*" because the shell's origin is
  // exactly what we are trying to learn; the reply is still origin-checked.
  try { window.parent.postMessage({ type: 'oblivion:theme-ready' }, '*'); } catch (error) {}
})();
`

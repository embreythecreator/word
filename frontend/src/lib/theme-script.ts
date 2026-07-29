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
  // Boot race: the shell may have posted before this document existed.
  // Announce and let it answer. Target "*" because the shell's origin is
  // exactly what we are trying to learn; the reply is still origin-checked.
  try { window.parent.postMessage({ type: 'oblivion:theme-ready' }, '*'); } catch (error) {}
})();
`

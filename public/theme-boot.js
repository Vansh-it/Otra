/* Applies the Time Machine URL context before first paint.
 *
 * Kept as an external file (not an inline script) so the production
 * Content-Security-Policy can use `script-src 'self'` without
 * `'unsafe-inline'`.
 */
try {
  var q = new URLSearchParams(location.search);
  document.documentElement.dataset.mode = q.get('mode') === 'then' ? 'then' : 'later';
  document.documentElement.dataset.historical = String(q.has('t'));
} catch (error) {
  /* URL context is optional. */
}

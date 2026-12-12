import { defineConfig } from 'astro/config';
import svelte from '@astrojs/svelte';
import { loadEnv } from 'vite';

// The AI runtime is a separate origin. It must be allowed by connect-src, and
// only that origin is added: no wildcard, no broadly open network access.
// loadEnv reads the root .env at config time, so the CSP and the bundle agree.
const env = loadEnv(process.env.NODE_ENV || 'development', process.cwd(), 'PUBLIC_');
const aiOrigins = (() => {
  try {
    const configured = env.PUBLIC_AI_API_URL || process.env.PUBLIC_AI_API_URL;
    const url = new URL(configured || 'http://127.0.0.1:8787');
    const origins = [url.origin];
    // The local runtime binds 127.0.0.1, but a browser on a `localhost` page
    // may dial either spelling of loopback. Allow both spellings on the same
    // port so the policy and the client can never disagree. Still exact
    // origins only: no scheme wildcard, no path wildcard.
    if (['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)) {
      const port = url.port ? `:${url.port}` : '';
      // IPv6 literals are not valid CSP host-sources, so only the two
      // spellings a browser can actually use for loopback are listed.
      for (const host of ['127.0.0.1', 'localhost']) {
        origins.push(`${url.protocol}//${host}${port}`);
      }
    }
    return [...new Set(origins)];
  } catch {
    return ['http://127.0.0.1:8787', 'http://localhost:8787'];
  }
})();
const aiConnectSrc = aiOrigins.join(' ');

// The OTRA Times live-edition service is a separate origin, like the AI
// runtime. Only exact configured origins are added, and the local defaults
// cover the documented development port. Without the service the front page
// stays a labelled static snapshot.
const timesOrigins = (() => {
  try {
    const configured = env.PUBLIC_TIMES_API_URL || process.env.PUBLIC_TIMES_API_URL;
    const url = new URL(configured || 'http://127.0.0.1:8788');
    const origins = [url.origin];
    if (['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)) {
      const port = url.port ? `:${url.port}` : '';
      for (const host of ['127.0.0.1', 'localhost']) {
        origins.push(`${url.protocol}//${host}${port}`);
      }
    }
    return [...new Set(origins)];
  } catch {
    return ['http://127.0.0.1:8788', 'http://localhost:8788'];
  }
})();
const timesConnectSrc = timesOrigins.join(' ');

export default defineConfig({
  integrations: [svelte()],
  output: 'static',
  // Astro emits a per-page <meta http-equiv="content-security-policy"> with
  // SHA-256 hashes for the inline hydration bootstrap it generates, so no
  // inline script needs 'unsafe-inline'. `style-src` keeps 'unsafe-inline'
  // because Highcharts writes inline styles at runtime.
  security: {
    csp: {
      directives: [
        "default-src 'self'",
        // Wikimedia Commons is the only external image provider. Keep the
        // policy to that exact upload host rather than opening every HTTPS URL.
        "img-src 'self' data: blob: https://upload.wikimedia.org https://thumb.wikimedia.org",
        "font-src 'self' data:",
        `connect-src 'self' ${aiConnectSrc} ${timesConnectSrc}`,
        `media-src 'self' blob: ${aiConnectSrc}`,
        "object-src 'none'",
        // frame-ancestors is ignored in a <meta> CSP. Clickjacking is handled
        // by X-Frame-Options: DENY in public/_headers (and at the proxy).
        "base-uri 'self'",
        "form-action 'self'",
        "worker-src 'self' blob:",
      ],
      styleDirective: { resources: ["'self'", "'unsafe-inline'"] },
    },
  },
  server: { host: '0.0.0.0', port: 4173 },
  vite: {
    cacheDir: process.argv.includes('build') ? '.sites-runtime/vite-build' : '.sites-runtime/vite-preview',
    optimizeDeps: {
      include: [
        'highcharts',
        'highcharts/modules/stock',
        'highcharts/modules/heatmap',
        'highcharts/modules/accessibility',
        'highcharts/modules/map',
      ],
    },
    server: { allowedHosts: ['terminal.local'] },
  },
  devToolbar: { enabled: false },
});

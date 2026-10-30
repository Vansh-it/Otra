import { defineConfig } from 'astro/config';
import svelte from '@astrojs/svelte';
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
        "img-src 'self' data: blob: https:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "frame-ancestors 'none'",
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

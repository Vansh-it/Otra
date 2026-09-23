import { defineConfig } from 'astro/config';
import svelte from '@astrojs/svelte';
export default defineConfig({
  integrations: [svelte()],
  output: 'static',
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

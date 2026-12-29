import { defineConfig } from 'astro/config';
import tailwindcss from '@tailwindcss/vite';
import react from '@astrojs/react';
import { readdirSync } from 'node:fs';
import { previewApi } from './src/lib/dev-api.mjs';

export default defineConfig({
  output: 'static',
  server: { host: '0.0.0.0', allowedHosts: ['lambdax220'] },
  integrations: [react(), {
    name: 'unirank-preview',
    hooks: {
      'astro:config:setup': ({ command, config, updateConfig }) => {
        if (command === 'dev') updateConfig({ vite: { plugins: [previewApi(config.root)] } });
        if (command === 'build') {
          const files = readdirSync(config.publicDir, { recursive: true, withFileTypes: true });
          for (const entry of files) {
            if (entry.isDirectory() ? entry.name === 'system' :
              entry.isFile() && ['_headers', '_redirects', 'favicon.svg', 'unirank.svg', 'panel.js', 'panel.css', 'status.html'].includes(entry.name)) continue;
            throw Error('Unexpected public asset: ' + entry.name);
          }
        }
      },
    },
  }],
  vite: { plugins: [tailwindcss()] },
});

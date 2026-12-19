import { defineConfig } from 'astro/config';
import tailwindcss from '@tailwindcss/vite';
import react from '@astrojs/react';
import { exportSite } from './scripts/campus/export-site.mjs';
import { generateReuseAlbums } from './scripts/campus/reuse-albums.mjs';

export default defineConfig({
  output: 'static',
  server: {
    host: '0.0.0.0',
    allowedHosts: ['lambdax220'],
  },
  integrations: [react(), {
    name: 'campus-release',
    hooks: {
      'astro:config:setup': async ({ command }) => {
        if (command === 'build' || command === 'dev') {
          await exportSite({ rootDir: process.cwd() });
          await generateReuseAlbums({ rootDir: process.cwd() });
        }
      },
    },
  }],
  vite: { define: { __CAMPUS_QA__: 'false' }, plugins: [tailwindcss()] },
});

import { defineConfig } from 'astro/config';
import tailwindcss from '@tailwindcss/vite';
import react from '@astrojs/react';
import { reuseDevAssets } from './src/lib/dev-campus.mjs';

export default defineConfig({
  output: 'static',
  server: { host: '0.0.0.0', allowedHosts: ['lambdax220'] },
  integrations: [react(), {
    name: 'unirank-preview',
    hooks: {
      'astro:config:setup': ({ command, config, updateConfig, logger }) => {
        if (command === 'dev') updateConfig(reuseDevAssets(config.root, logger));
      },
    },
  }],
  vite: { define: { __CAMPUS_QA__: 'false' }, plugins: [tailwindcss()] },
});

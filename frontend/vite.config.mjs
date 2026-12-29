import { schoolRoute } from './src/lib/dev-api.mjs';

export default {
  appType: 'mpa',
  plugins: [{
    name: 'school-links',
    configurePreviewServer(server) {
      server.middlewares.use(schoolRoute);
    },
  }],
};

import { schoolRoute, statusRoute } from './src/lib/dev-api.mjs';

export default {
  appType: 'mpa',
  plugins: [{
    name: 'school-links',
    configurePreviewServer(server) {
      server.middlewares.use(schoolRoute);
      server.middlewares.use(statusRoute);
    },
  }],
};

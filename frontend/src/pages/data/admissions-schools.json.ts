import { scanSchools } from '../../../scripts/gaokao/schools.mjs';

export function GET() {
  if (import.meta.env.DEV && process.env.UNIRANK_SAMPLE_DIR) return Response.json({});
  return Response.json(scanSchools().directory);
}

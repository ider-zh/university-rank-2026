import { scanSchools } from '../../../scripts/gaokao/schools.mjs';

export function GET() {
  return Response.json(scanSchools().directory);
}

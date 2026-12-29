import { readFileSync } from 'node:fs';
import { validateSchoolProfile } from '../../../contracts/school-profile.mjs';

const [file, release, qid] = process.argv.slice(2);
const result = validateSchoolProfile(JSON.parse(readFileSync(file, 'utf8')), { release, qid });
if (!result.ok) process.exitCode = 42;

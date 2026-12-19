import verified from '../data/gaokao-links.json';
import { labels, type Language } from '../lib/gaokao-copy';

// Only independently reviewed, one-to-one pairs belong in this file.
type Pair = { school_id: number; qid: string; title: string };
const pairs: Pair[] = verified;

export function verifiedSchool(id: string) {
  return pairs.find(pair => String(pair.school_id) === id);
}

export default function GaokaoLink({ qid, locale }: { qid: string; locale: Language }) {
  const pair = pairs.find(entry => entry.qid === qid);
  return pair ? <a className="editorial-link mb-6" href={`/${locale}/gaokao/school/?school=${pair.school_id}`}>
    {labels(locale).title} <span aria-hidden>→</span>
  </a> : null;
}

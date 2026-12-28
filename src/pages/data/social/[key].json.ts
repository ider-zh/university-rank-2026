import type { APIRoute } from 'astro';
import { socialCatalog } from '../../../lib/social-catalog';

export function getStaticPaths() {
  return Array.from(socialCatalog.values(), record => ({
    params: { key: `${record.qid}-${record.version}` },
    props: { record },
  }));
}

export const GET: APIRoute = ({ props }) => Response.json(props.record);

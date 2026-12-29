import { pathToFileURL } from 'node:url';
import { openAggregateStore, dayKey } from './aggregate-store.mjs';

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const day = process.argv[2] || dayKey();
  const store = openAggregateStore();
  try {
    console.log(JSON.stringify(store.metrics(day), null, 2));
  } finally {
    store.close();
  }
}

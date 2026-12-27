import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { buildSync } from 'esbuild';

const { outputFiles } = buildSync({
  entryPoints: ['src/components/SchoolMetrics.tsx'], outdir: 'out',
  bundle: true, platform: 'node', format: 'cjs', packages: 'external', write: false, jsx: 'automatic',
});
const component = { exports: {} };
const script = outputFiles.find(file => file.path.endsWith('.js'));
const styles = outputFiles.find(file => file.path.endsWith('.css'));
new Function('module', 'exports', 'require', script.text)(
  component, component.exports, createRequire(import.meta.url),
);
const render = (university, rank) => renderToStaticMarkup(
  createElement(component.exports.default, { university, rank, locale: 'en' }),
);

test('bars retain the 100-point scale and genuine zero; absent scores never become zero', () => {
  const metrics = { academic: 0, reputation: 0.38, faculty: null, alumnus: NaN, financial: -1 };
  const html = render({ metrics, sourceScore: 0.12345 }, 17);
  assert.match(html, /metric-grid/);
  assert.match(styles.text, /repeat\(auto-fit, minmax/);
  assert.match(html, /Site rank 17.*Score 12.35 \/ 100/);
  assert.match(html, /Reputation.*38.00.*width:38%.*Academic.*0.00.*width:0%/);
  assert.doesNotMatch(html, /Faculty|Funding|Alumni|NaN/);
  assert.equal((html.match(/<dd /g) || []).length, 2);
  assert.equal(render({ metrics: {} }), '');
  const onlyZero = render({ metrics: { alumnus: 0 } });
  assert.match(onlyZero, /Alumni.*0.00/);
  assert.doesNotMatch(onlyZero, /Site rank|Score /);
});

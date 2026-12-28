import test from 'node:test';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { displayRank, introductionLead, schoolInitial } from '../src/lib/school-detail.mjs';
import { isSocialLink, requestSocialLinks, validSocialLinks } from '../src/lib/school-social.mjs';
import { readPublicSocial } from '../src/lib/school-social-node.mjs';

test('detail initials skip punctuation and keep the complete first grapheme', () => {
  for (const [name, expected] of [
    ['「北京大学」', '北'], ['  …“Weill Cornell”', 'W'], ['・か\u3099く', 'か\u3099'],
    ['(École)', 'É'], ['E\u0301cole', 'E\u0301'], ['𠮷野', '𠮷'], ['👩🏽‍🎓 School', '👩🏽‍🎓'],
    [' -- 3D', '3'], [' …「 」 ', ''], ['', ''],
  ]) assert.equal(schoolInitial(name), expected);
});

test('only a valid admission rank can appear as the site rank, even when sourceRank exists', () => {
  assert.equal(displayRank({ siteRank: 3, sourceRank: 16 }), 3);
  assert.equal(displayRank({ sourceRank: 8 }), undefined);
  for (const siteRank of [undefined, null, 0, -2, NaN, Infinity, '1', 1.1]) {
    assert.equal(displayRank({ siteRank, sourceRank: 8 }), undefined);
  }
});

test('mobile lead respects natural boundaries, emphasis and very short remainders', () => {
  assert.equal(introductionLead('短い紹介。'), '');
  assert.equal(introductionLead('学校简介。\n\n' + '正文'.repeat(140)), '学校简介。');
  assert.match(introductionLead('大学'.repeat(250)), /^大学.*…$/);
  assert.equal(introductionLead('https://example.org/' + 'a'.repeat(520)), '');
  const intro = '学校の歴史'.repeat(14) + '。';
  assert.equal(introductionLead(intro + '学問'.repeat(90)), intro);
  const en = 'A university '.repeat(11) + 'at https://example.org/department.of.history today.';
  assert.equal(introductionLead(en + ' More details.'.repeat(35)), en);
  const bold = '**' + '校史'.repeat(40) + '。院系**。';
  assert.equal(introductionLead(bold + '正文'.repeat(90)), bold);
  assert.equal(introductionLead('校史'.repeat(90) + '。很短。'), '');
});

const row = (platform, url) => ({ platform, canonical_url: url });
const x = row('x', 'https://x.com/CampusTest');
const youtube = row('youtube', 'https://www.youtube.com/@CampusTest');
test('only canonical platform homepages pass', () => {
  for (const entry of [x, youtube,
    row('youtube', 'https://www.youtube.com/channel/UC' + 'a'.repeat(22)),
    row('facebook', 'https://www.facebook.com/CampusTest'),
    row('facebook', 'https://www.facebook.com/UP'),
    row('instagram', 'https://www.instagram.com/test.campus'),
    row('bilibili', 'https://space.bilibili.com/123456'),
    row('weibo', 'https://weibo.com/u/123456')]) assert.ok(isSocialLink(entry));
  for (const entry of [null, [], {}, { ...x, scope: 'faculty' }, { ...x, approved: false },
    row('facebook', 'https://www.facebook.com/me'), row('facebook', 'https://www.facebook.com/pg'),
    row('facebook', 'https://www.facebook.com/a..b'), row('instagram', x.canonical_url), row('constructor', 'https://example.org/'),
    row('weibo', 'https://weibo.com/u/12345/post'), row('bilibili', 'https://www.bilibili.com/video/BV123'),
    row('youtube', 'https://www.youtube.com/watch?v=demo'), row('youtube', 'https://youtu.be/x'),
    row('facebook', 'https://www.facebook.com/sharer.php'), row('facebook', 'https://www.facebook.com/login.php'), row('instagram', 'https://www.instagram.com/reels'),
    ...['http://x.com/CampusTest','javascript:alert(1)','https://x.com.evil.test/CampusTest',
      'https://x.com@evil.test/CampusTest','https://user@x.com/CampusTest','https://x.com:443/CampusTest',
      'https://x.com/intent','https://x.com/Share','https://x.com/../CampusTest','https://x.com/a%2fb',
      'https://x.com/CampusTest/status/123','https://x.com/CampusTest?a=b','https://x.com/CampusTest#news',
      'https://x.com/CampusTest\n'].map(url => row('x', url))
  ]) assert.equal(isSocialLink(entry), false, JSON.stringify(entry));
  assert.equal(validSocialLinks([x, row('x','https://x.com/CampusTest2')]), false);
  assert.equal(validSocialLinks([]), false);
});

test('only the approved projection enters the build and ambiguous ownership fails closed', t => {
  const dir = mkdtempSync(join(tmpdir(), 'rank-social-'));
  t.after(() => rmSync(dir, {recursive: true, force: true}));
  const read = () => readPublicSocial(dir, new Set(['Q1','Q2']));
  const write = (by_qid, file = 'social-public.json') =>
    writeFileSync(join(dir,file), JSON.stringify({schema_version: 1, by_qid}));
  write({Q2:[youtube]}, 'social-preview.json');
  assert.equal(read().size, 0);
  write({});
  assert.equal(read().size, 0);
  write({Q1:[x]});
  assert.deepEqual([...read().keys()], ['Q1']);
  const original = read().get('Q1').version;
  write({Q1:[youtube]});
  assert.notEqual(read().get('Q1').version, original);
  for (const input of [{Q1:[x,x]}, {Q1:[x],Q2:[x]}, {Q3:[x]}, {Q1:[{...x,status:'pending'}]}, {Q1:[]}, {'../Q1':[x]}]) {
    write(input);
    assert.throws(read);
  }
});

test('query detail requests only its own row and rejects stale or malformed responses', async t => {
  const version = createHash('sha256').update(JSON.stringify([x])).digest('hex').slice(0, 16);
  let payload = {qid:'Q1',version,links:[x]};
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json(payload));
  const load = () => requestSocialLinks('Q1', version, new AbortController().signal);
  assert.deepEqual(await load(), [x]);
  assert.equal(request.mock.calls[0].arguments[0], '/data/social/Q1-' + version + '.json');
  for (const bad of [{qid:'Q2'}, {version:'old'}, {links:[x,x]}, {links:[youtube]}, {links:[row('x','https://x.com/share')]}]) {
    payload = {qid:'Q1',version,links:[x],...bad};
    assert.deepEqual(await load(), []);
  }
});

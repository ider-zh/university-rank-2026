import sax from 'sax';
import { decodeHTML } from 'entities';
import { parse } from 'ultrahtml';
import { querySelector as one, querySelectorAll as all } from 'ultrahtml/selector';

function feed(name, url, path, language = 'en') {
  return { name, feed: url, list: url, path, language };
}
const dated = /^\/\d{4}\/\d\d\/\d\d\/[\w-]+\/$/;
const slug = /^\/[a-z0-9-]+\/$/;
const months = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
function calendar(day, month, year) {
  return [year, pad(months.indexOf(month) + 1), pad(day)].join('-');
}

// Each profile controls both the network destinations and the permitted article paths.
export const sources = new Map([
  ['Q49108', {
    name: 'MIT News', feed: 'https://news.mit.edu/rss/feed',
    list: 'https://news.mit.edu/topic/research', path: /^\/\d{4}\/[\w-]+$/,
    rows: 'article', title: '.term-page--news-article--item--title--link',
  }],
  ['Q13371', {
    name: 'Harvard Gazette', feed: 'https://news.harvard.edu/gazette/feed/',
    list: 'https://news.harvard.edu/gazette/archives/', path: /^\/gazette\/story\/\d{4}\/\d{2}\/[\w-]+\/?$/,
    rows: '.hentry', title: '.hentry__title a',
  }],
  ['Q738236', {
    name: 'NUS News', feed: 'https://news.nus.edu.sg/feed/',
    list: 'https://news.nus.edu.sg/', path: /^\/[a-z0-9-]+\/$/,
    rows: 'a.pp-tile-item-container', title: '.pp-tile-item-heading',
    date(row) {
      const field = key => text(one(row, '.pp-tile-item-date-' + key));
      const month = 'January February March April May June July August September October November December'
        .split(' ').indexOf(field('month')) + 1;
      return `${field('year')}-${pad(month)}-${pad(field('day'))}T${text(one(row, '.pp_release_time'))}:00+08:00`;
    },
  }],
  ['Q16952', {
    name: '北京大学新闻网', language: 'zh-Hans', list: 'https://news.pku.edu.cn/xwzh2.htm',
    path: /^\/info\/\d+\/\d+\.htm$/, rows: 'a', title: 'h3.title',
    date: row => text(one(row, 'p.time')).replaceAll('/', '-'),
  }],
  ['Q16955', {
    name: '清华新闻网', language: 'zh-Hans', list: 'https://www.tsinghua.edu.cn/news/zxdt.htm', upgrade: true,
    path: /^\/info\/\d+\/\d+\.htm$/, rows: 'a', title: 'p.bt',
    date: row => text(one(row, '.sj span')).replace('.', '-') + '-' + pad(text(one(row, '.sj p'))),
  }],
  ['Q41506', feed('Stanford Engineering', 'https://engineering.stanford.edu/news/all/rss', /^\/news\/[\w-]+$/)],
  ['Q34433', {
    ...feed('Oxford Computer Science', 'https://www.cs.ox.ac.uk/feeds/News-All.xml', /^\/news\/\d+-full\.html$/),
    upgrade: true, accept: row => / oucl-((Research|Teaching|Department)-news|Awards|Publications)-\d+$/.test(row.guid),
  }],
  ['Q35794', feed('University of Cambridge', 'https://www.cam.ac.uk/news/feed', /^\/(?:research\/)?news\/[\w-]+$/)],
  ['Q336264', feed('京都大学', 'https://www.kyoto-u.ac.jp/ja/rss.xml', /^\/ja\/news\/\d{4}-\d\d-\d\d(?:-\d+)?$/, 'ja')],
  ['Q168756', feed('Berkeley News', 'https://news.berkeley.edu/feed/', dated)],
  ['Q391028', feed('UBC News', 'https://news.ubc.ca/feed/', /^\/\d{4}\/\d\d\/[\w-]+\/$/)],
  ['Q230492', feed('University of Michigan News', 'https://news.umich.edu/feed/', slug)],
  ['Q49213', feed('UT News', 'https://news.utexas.edu/feed/', dated)],
  ['Q457281', feed('Illinois News Bureau', 'https://news.illinois.edu/feed/', slug)],
  ['Q49115', feed('Cornell Chronicle', 'https://news.cornell.edu/rss/all/feed.xml', /^\/stories\/\d{4}\/\d\d\/[\w-]+$/)],
  ['Q174710', feed('UCLA Newsroom', 'https://newsroom.ucla.edu/rss.xml', /^\/(?:releases|stories)\/[\w-]+$/)],
  ['Q21578', feed('Princeton University News', 'https://www.princeton.edu/feed', /^\/news\/\d{4}\/\d\d\/\d\d\/[\w-]+$/)],
  ['Q161562', feed('Caltech News', 'https://www.caltech.edu/about/news/rss', /^\/about\/news\/[\w-]+$/)],
  ['Q29052', feed('Vanderbilt University News', 'https://news.vanderbilt.edu/feed/', dated)],
  ['Q632891', feed('McMaster News', 'https://news.mcmaster.ca/feed/', slug)],
  ['Q230899', feed('University of Manchester', 'https://www.manchester.ac.uk/about/news/feed/', /^\/about\/news\/[\w-]+\/$/)],
  ['Q149990', feed('Rochester News Center', 'https://www.rochester.edu/newscenter/feed/', /^\/newscenter\/[\w-]+-\d+\/$/)],
  ['Q1057199', feed('北海道大学', 'https://www.hokudai.ac.jp/atom.xml', /^\/pr\/[\w-]+\/[\w-]+\.html$/, 'ja')],
  ['Q180865', {
    name: 'University of Toronto', list: 'https://www.utoronto.ca/news',
    path: /^\/news\/[\w-]+$/, rows: 'a.news-grid-item', title: '.headline',
    date(row) {
      const [month, day, year] = text(one(row, '.date')).trim().split(/,?\s+/);
      return calendar(day, month.slice(0, 3), year);
    },
  }],
  ['Q838330', feed('UW–Madison News', 'https://news.wisc.edu/feed/', slug)],
  ['Q219563', feed('UW News', 'https://www.washington.edu/news/feed/', /^\/news\/\d{4}\/\d\d\/\d\d\/[\w-]+\/$/)],
  ['Q835960', feed('Jornal da USP', 'https://jornal.usp.br/feed/', /^\/(?:[\w-]+\/){1,3}[\w-]+\/$/, 'pt-BR')],
  ['Q495015', {
    name: '复旦大学新闻文化网', language: 'zh-Hans', list: 'https://news.fudan.edu.cn/zhxw/list.htm',
    path: /^\/\d{4}\/\d{4}\/c\d+a\d+\/page\.htm$/, rows: '.news_box', title: '.news_title a',
    date: row => text(one(row, '.news_time .times')),
  }],
  ['Q525169', {
    name: '上海交通大学新闻学术网', language: 'zh-Hans', list: 'https://news.sjtu.edu.cn/jdyw/index.html',
    path: /^\/jdyw\/\d{8}\/\d+\.html$/, rows: 'a.card', title: 'p.dot',
    date: row => text(one(row, '.time span')).replace(/[年月]/g, '-').replace('日', ''),
  }],
  ['Q683580', {
    name: '南京大学新闻网', language: 'zh-Hans', list: 'https://www.nju.edu.cn/xww/zhxw.htm',
    path: /^\/info\/\d+\/\d+\.htm$/, rows: 'a.flex', title: 'h3.l2',
    date: row => text(one(row, '.kxdt-l span')) + '-' + text(one(row, '.kxdt-l p')),
  }],
  ['Q951305', {
    name: 'UCT News', list: 'https://www.news.uct.ac.za/article/-action/list/-archive/news/-category/all/-year/all/-month/all',
    path: /^\/article\/-\d{4}-\d\d-\d\d-[\w-]+$/, rows: '.vertical-center', title: 'a',
    date: row => calendar(...text(one(row, '.date-tag')).trim().split(/\s+/)),
  }],
  ['Q127990', {
    name: 'Australian National University', list: 'https://www.anu.edu.au/news/all-news',
    path: /^\/news\/all-news\/[\w-]+$/, rows: '.order-lg-1', title: 'h3 a',
    date: row => calendar(...['.day', '.month', '.year'].map(key => text(one(row, key)))),
  }],
  ['Q492467', {
    name: 'University of Auckland', list: 'https://www.auckland.ac.nz/en/news.html',
    path: /^\/en\/news\/\d{4}\/\d\d\/\d\d\/[\w-]+\.html$/, rows: '.news-feature__content', title: 'h3 a',
    date: row => one(row, '.news-feature__publish-date')?.attributes['data-news-feature-article-date']?.split('/').reverse().join('-'),
  }],
]);

// Independent newsrooms publish on their own schedules, unlike fallback mirrors.
export const supplements = new Map([
  ['Q13371', [{
    name: 'Harvard Medical School', list: 'https://hms.harvard.edu/news/search',
    path: /^\/news\/[a-z0-9]+(?:-[a-z0-9]+)+$/,
    rows: '.hms_card[data-entity-display="search_result"]', title: 'h2 a',
    teaser: '.every_card__details .field-teaser-text',
    date: row => one(row, '.every_card__details time')?.attributes.datetime,
  }, feed('Harvard T.H. Chan School of Public Health', 'https://hsph.harvard.edu/feed/', /^\/news\/[a-z0-9-]+\/$/)]],
]);

export const secondary = new Map([
  ['Q34433', { name: 'Oxford Mathematical Institute', list: 'https://www.maths.ox.ac.uk/news',
    path: /^\/node\/\d+$/, rows: 'tr', title: 'h2 a' }],
  ['Q41506', feed('Stanford Law School', 'https://law.stanford.edu/feed/', dated)],
  ['Q336264', feed('Kyoto University', 'https://www.kyoto-u.ac.jp/en/rss.xml', /^\/en\/news\/\d{4}-\d\d-\d\d(?:-\d+)?$/)],
]);

export const futurity = {
  name: 'Futurity', media: true, list: 'https://www.futurity.org/', path: /^\/[a-z0-9-]+-\d+\/$/,
};

export const eureka = {
  name: 'EurekAlert!', media: true, list: 'https://www.eurekalert.org/news-releases/browse',
  path: /^\/news-releases\/\d+$/,
};

export function releases(html, school) {
  return all(parse(html), 'article.post').filter(card => school.matches(text(one(card, '.author'))))
    .map(card => one(card, 'a')?.attributes.href);
}

export function readRelease(html, url, school) {
  const doc = parse(html);
  if (!school.matches(text(one(doc, '.meta_institute')))) return;
  const contact = all(doc, '.contact-info a').some(a => {
    const host = /^mailto:[^@\s?]+@([a-z0-9.-]+)$/i.exec(a.attributes.href)?.[1]?.toLowerCase();
    if (!host) return false;
    // Lund's English site is lunduniversity.lu.se. The university contact uses med.lu.se.
    return school.owns('https://' + host) || (school.host === 'lunduniversity.lu.se' && host.endsWith('.lu.se'));
  });
  const date = text(one(doc, '.release_date time')).trim().split('-');
  if (contact && date.length === 3) return { url, title: text(one(doc, 'h1.page_title')), date: calendar(...date) };
}

const pad = value => String(value).padStart(2, '0');
export function text(node) {
  if (!node) return '';
  if (node.type === 2) return decodeHTML(node.value);
  return (node.children ?? []).map(text).join('');
}

export function parseList(html, profile) {
  return all(parse(html), profile.rows).flatMap(row => {
    const title = one(row, profile.title);
    if (!title) return [];
    return [{
      title: text(title), url: (row.name === 'a' ? row : title).attributes.href,
      ...(profile.teaser && { summary: text(one(row, profile.teaser)) }),
      date: profile.date ? profile.date(row) : one(row, 'time')?.attributes.datetime,
    }];
  });
}

// Read only direct children. Ignore media:title, descriptions, modification dates and embedded markup.
const feedFields = new Map([['title', 'title'], ['link', 'url'], ['pubDate', 'date'],
  ['published', 'date'], ['dc:date', 'date'], ['guid', 'guid']]);

export function parseFeed(xml, { details = false } = {}) {
  const parser = sax.parser(true, { strictEntities: true });
  const items = [];
  const stack = [];
  let item, depth, field;
  parser.ondoctype = () => { throw new Error('Unexpected XML doctype'); };
  parser.onopentag = ({ name, attributes }) => {
    stack.push(name);
    if ((name === 'item' && stack.at(-2) === 'channel') || (name === 'entry' && stack.at(-2) === 'feed')) {
      item = {};
      depth = stack.length;
    } else if (item && stack.length === depth + 1) {
      if (name === 'link' && attributes.href) {
        if (!attributes.rel || attributes.rel === 'alternate') item.url = attributes.href;
      } else {
        field = feedFields.get(name);
        if (details && (name === 'description' || name === 'summary')) field = 'summary';
      }
    }
  };
  parser.ontext = parser.oncdata = value => {
    if (field) item[field] = (item[field] ?? '') + value;
  };
  parser.onclosetag = () => {
    if (item && stack.length === depth + 1) field = undefined;
    if (item && stack.length === depth) {
      items.push(item);
      item = undefined;
    }
    stack.pop();
  };
  parser.write(xml).close();
  return items;
}

export function searchResults(html, school) {
  return all(parse(html), '.category-post').flatMap(row => {
    const tag = one(row, '.title-secondary a');
    if (!school.matches(text(tag))) return [];
    return [one(row, 'a')?.attributes.href];
  });
}

export function readArticle(html, url, school) {
  const doc = parse(html);
  const anchors = all(doc, 'a');
  const tagged = anchors.some(a => a.attributes.href?.startsWith(futurity.list + 'university/')
    && a.attributes.rel === 'tag' && school.matches(text(a)));
  const attributed = anchors.some(a => school.owns(a.attributes.href)
    && /^\s*Source\s*:/i.test(text(a.parent)));
  if (!tagged || !attributed) return;
  const date = all(doc, 'meta').find(m => m.attributes.property === 'article:published_time');
  return { url, title: text(one(doc, 'h1')), date: date?.attributes.content };
}

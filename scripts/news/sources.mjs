import sax from 'sax';
import { decodeHTML } from 'entities';
import { parse } from 'ultrahtml';
import { querySelector as one, querySelectorAll as all } from 'ultrahtml/selector';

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
    name: '清华新闻网', language: 'zh-Hans', list: 'https://www.tsinghua.edu.cn/news/zxdt.htm',
    path: /^\/info\/\d+\/\d+\.htm$/, rows: 'a', title: 'p.bt',
    date: row => text(one(row, '.sj span')).replace('.', '-') + '-' + pad(text(one(row, '.sj p'))),
  }],
  ['Q41506', {
    name: 'Stanford Report', list: 'https://news.stanford.edu/news-archive',
    path: /^\/stories\/\d{4}\/\d{2}\/[\w-]+\/?$/, rows: 'article', title: 'h3 a',
  }],
  ['Q34433', {
    name: 'Oxford University', list: 'https://www.ox.ac.uk/news',
    path: /^\/news\/\d{4}-\d{2}-\d{2}-[\w-]+\/?$/, rows: 'article', title: 'h3 a',
  }],
]);

export const futurity = {
  name: 'Futurity', list: 'https://www.futurity.org/', path: /^\/[a-z0-9-]+-\d+\/$/,
};

const pad = value => String(value).padStart(2, '0');
function text(node) {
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
      date: profile.date ? profile.date(row) : one(row, 'time')?.attributes.datetime,
    }];
  });
}

// Read only direct children. Ignore media:title, descriptions, modification dates and embedded markup.
const feedFields = new Map([['title', 'title'], ['link', 'url'], ['pubDate', 'date'],
  ['published', 'date'], ['dc:date', 'date']]);

export function parseFeed(xml) {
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

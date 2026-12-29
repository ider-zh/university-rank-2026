import assert from 'node:assert/strict';
import test from 'node:test';
import { SITE_LOCALES, installLocaleMenu, installLocaleSwitchContext, localizedName, localeHref } from '../src/lib/locale-routing.mjs';

test('all homepage locales route into the same ranking section', () => {
  assert.deepEqual(SITE_LOCALES, ['zh', 'en', 'ja']);
  for (const lang of SITE_LOCALES) {
    assert.equal(localeHref('/', lang, {hash:'#rankings'}), '/' + lang + '/#rankings');
    assert.equal(localeHref('/ja/image-credits/', lang, {hash:'#Q49117'}), '/' + lang + '/image-credits/#Q49117');
  }
});

test('empty Astro attributes and explicit target attributes both preserve the school and live filters', () => {
  const handlers = {};
  const location = { origin:'https://www.unirank.net', search:'?id=Q49117', hash:'#news' };
  const links = ['ja','en'].map(lang => ({
    href: '/' + lang + '/university/',
    getAttribute: () => lang === 'ja' ? '' : lang,
    setAttribute(name, value) { this[name] = value; },
    closest() { return this; }
  }));
  const doc = { querySelectorAll:()=>links, addEventListener(k,fn){handlers[k]=fn;} };
  installLocaleSwitchContext(doc, {location,addEventListener:doc.addEventListener});
  assert.equal(links[0].href, '/ja/university/?id=Q49117#news');
  location.search += '&province=22';
  handlers['unirank:locationchange']();
  assert.equal(links[1].href,'/en/university/?id=Q49117&province=22#news');
  location.hash='#gallery';
  handlers.click({target:links[0]});
  assert.equal(links[0].href,'/ja/university/?id=Q49117&province=22#gallery');
});

test('a missing catalog translation falls back to English',()=>{
  assert.equal(localizedName({ja:' ',en:'English name',zh:'中文'},'ja'),'English name');
  assert.equal(localizedName({ja:'日本語',en:'English name'},'ja'),'日本語');
});

test('language menu opens, moves keyboard focus, and closes on Escape', () => {
  const handlers = {};
  const items = [
    { focused:false, focus(){ this.focused=true; }, getAttribute(){ return 'zh'; } },
    { focused:false, focus(){ this.focused=true; }, getAttribute(){ return 'en'; } },
  ];
  const panel = {
    hidden: true,
    querySelectorAll: () => items,
    addEventListener(key, fn) { panelHandlers[key] = fn; },
  };
  const panelHandlers = {};
  const trigger = {
    attrs: {}, focused:false,
    focus(){ this.focused=true; },
    setAttribute(name,value){ this.attrs[name]=value; },
    addEventListener(key, fn){ triggerHandlers[key]=fn; },
  };
  const triggerHandlers = {};
  const menu = {
    contains(){ return true; },
    querySelector(selector) {
      return selector === '[data-language-trigger]' ? trigger : panel;
    },
  };
  const doc = {
    activeElement: items[0],
    querySelectorAll(selector) { return selector === '[data-language-menu]' ? [menu] : []; },
    addEventListener(key, fn){ handlers[key]=fn; },
  };
  installLocaleMenu(doc, null);
  triggerHandlers.click();
  assert.equal(panel.hidden, false);
  assert.equal(trigger.attrs['aria-expanded'], 'true');
  triggerHandlers.keydown({ key:'ArrowDown', preventDefault(){} });
  assert.equal(items[0].focused, true);
  panelHandlers.keydown({ key:'ArrowDown', preventDefault(){} });
  assert.equal(items[1].focused, true);
  panelHandlers.keydown({ key:'Escape', preventDefault(){} });
  assert.equal(panel.hidden, true);
  assert.equal(trigger.attrs['aria-expanded'], 'false');
  assert.equal(trigger.focused, true);
});

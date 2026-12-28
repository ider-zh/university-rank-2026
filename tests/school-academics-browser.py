"""Local Chromium checks for degree projections, disclosure, rankings and admissions.
Shares the static response router with the school statistics tests. No network.
"""
import importlib.util
from pathlib import Path
import json
from playwright.sync_api import expect, sync_playwright

spec = importlib.util.spec_from_file_location('stats', Path(__file__).with_name('school-stats-browser.py'))
stats = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stats)
stats.prefix = '/data/school-degrees/v1/'
stats.school = pku = 'Q16952'
report = stats.report
report.update(majors={}, provinces=[], routes=[])


class Fixture(stats.Fixture):
    limit = None
    geo = None

    def route(self, r):
        if self.limit and r.request.url.endswith('school-provinces.json'):
            obj = json.loads((stats.root / r.request.url[len(stats.host)+1:]).read_bytes())
            obj['schools']['31'] = obj['schools']['31'][:self.limit]
            return r.fulfill(json=obj)
        if r.request.url.endswith('/api/v1/geo/province') and self.geo:
            return r.fulfill(json=self.geo)
        return super().route(r)


def sample():
    rows = []
    for kind, year, counts in [('national_key', 2007, dict(first_level=2)),
                               ('masters', 2025, dict(first_level=27, professional_categories=0)),
                               ('doctoral', 2025, dict(first_level=12, professional_categories=3))]:
        rows.append(dict(kind=kind, year=year, counts=counts, reviewed=True, school_qid=pku))
    return dict(schema_version=1, qid=pku, school_verified=True, publication='approved', groups=rows)


def layout(t, selector):
    result = t.evaluate("""selector => {
      const roots=[...document.querySelectorAll(selector)];
      const errors=roots.flatMap(e=>[e,...e.querySelectorAll('*')]).filter(e=>e.clientWidth &&
        e.scrollWidth>e.clientWidth+2 && !e.matches('.sr-only,select,option,input,caption'))
        .map(e=>[e.className,e.scrollWidth,e.clientWidth,e.textContent.slice(0,18)]);
      return {selector, width:innerWidth, root:document.documentElement.scrollWidth, errors}
    }""", selector)
    report['layouts'].append(result)
    assert not result['errors'] and result['root'] <= result['width'], result


def schools(b, lang, query, width):
    f = Fixture(b, width)
    t = f.t
    q = t.locator
    f.publish(sample())
    f.open(lang, query, pku)
    expect(q('#degrees')).to_be_visible()
    expect(q('#school-links [href="#degrees"]')).to_have_count(1)
    assert f.requests == ['index.json', f.name]
    assert q('#degrees dd span').all_text_contents() == ['12','3','27','0','2']
    assert q('#degrees h2').inner_text().strip() == {
        'zh':'学位授权与重点学科','en':'Degree authorizations & key disciplines','ja':'学位授与認可と重点学科'}[lang]
    expect(q('#gaokao')).to_have_count(int(lang == 'zh'))
    expect(q('.external-ranks > div')).to_have_count(4)
    if lang == 'zh':
        assert [s.strip(' ·') for s in q('.external-ranks span').all_text_contents()] == ['2025']*2+['2024']*2
        assert q('.external-ranks .display').all_text_contents() == ['14名','13名','24名','31名']
    else:
        expect(q('.external-ranks span')).to_have_count(0)
    for size in ([16,32] if width <= 375 else [16]):
        t.evaluate("n=>document.documentElement.style.fontSize=n+'px'",size)
        layout(t, '#degrees,.external-ranks')
    f.open(lang,query,'Q13371')
    expect(q('.outcome-defs')).to_have_count(4)
    expect(q('.external-ranks span')).to_have_count(0)
    assert not f.requests
    for i in range(4):
        s = q('.outcome-defs summary').nth(i)
        s.tap() if width < 768 else s.press('Enter')
        expect(q('.outcome-defs[open]')).to_have_count(i+1)
        expect(q('.outcome-scope').nth(i)).to_be_visible()
    q('.outcome-defs summary').nth(2).press('Space')
    expect(q('.outcome-defs[open]')).to_have_count(3)
    if width <= 375:
        t.evaluate("document.documentElement.style.fontSize='32px'")
    layout(t, '.outcome-grid,.external-ranks')
    t.close()
    report['routes'].append([lang,query,width])
    print('schools',lang,query,width,flush=True)


def updates(b):
    f = Fixture(b,375)
    t = f.t
    q = t.locator
    def empty():
        t.wait_for_load_state('networkidle')
        expect(q('#degrees, #school-links [href="#degrees"]')).to_have_count(0)
    def switch():
        t.evaluate("history.pushState(null,'','?id=Q16955');dispatchEvent(new PopStateEvent('popstate'))")
        expect(q('#overview')).to_have_attribute('data-school-profile','Q16955')
    for error in ['empty','pending','qid','digest','duplicate','withdrawn','loaded','delayed']:
        packet = sample()
        if error == 'pending':
            packet['groups'][0]['reviewed'] = False
        if error == 'qid':
            packet['groups'][0]['school_qid'] = 'Q16955'
        f.publish(packet)
        if error == 'duplicate':
            f.publish(f.files[f.name].replace(b'"year"', b'"ye\\u0061r":2001,"year"',1))
        if error == 'digest':
            f.files[f.name] += b' '
        if error == 'empty':
            f.files.clear()
        f.hold = error == 'delayed'
        f.open('en',True,pku)
        if error == 'delayed':
            for _ in range(100):
                if f.pending:
                    break
                t.wait_for_timeout(30)
            switch()
            f.pending.pop().fulfill(body=f.files[f.name], content_type='application/json')
        if error in ('withdrawn','loaded'):
            expect(q('#degrees')).to_be_visible()
            if error == 'withdrawn':
                f.files.clear()
                t.reload()
            else:
                switch()
        empty()
        assert len(f.requests) == (1 if error=='empty' else 3 if error=='withdrawn' else 2)
        report['checks'].append(error)
    t.close()


def picker(b, width):
    f = Fixture(b,width)
    t = f.t
    q = t.locator
    if width == 320:
        t.add_init_script("Object.defineProperty(window,'localStorage',{get(){throw new Error('disabled')}})")
    select = q('[name=province]')
    options = q('.g-picker-options button')
    search = q('#province-panel input')
    f.open('zh',width<768,pku,('&' if width<768 else '?')+'province=11#gaokao')
    expect(select).to_have_attribute('value','11')
    select.tap() if width<768 else select.press('Enter')
    expect(search).to_be_focused()
    expect(options).to_have_count(24)
    expect(q('.g-picker-options [aria-pressed=true]')).to_have_text('北京')
    layout(t,'.g-filters')
    search.fill('河')
    expect(options).to_have_count(2)
    search.press('ArrowDown')
    expect(options.first).to_be_focused()
    t.keyboard.press('End')
    expect(options.last).to_be_focused()
    t.keyboard.press('Escape')
    expect(select).to_be_focused()
    expect(select).to_have_attribute('value','11')
    select.click()
    search.fill('没有的省')
    expect(options).to_have_count(0)
    q('.g-picker-search button').first.click()
    expect(search).to_be_focused()
    search.fill('河北')
    expect(options).to_have_count(1)
    options.first.tap() if width<768 else search.press('Enter')
    expect(select).to_be_focused()
    expect(select).to_have_attribute('value','13')
    expect(q('#institutions,#majors').first).to_be_visible()
    assert 'province=13' in t.url
    q('[name=year]').focus()
    q('[name=year]').select_option('2025')
    expect(q('[name=year]')).to_be_focused()
    expect(select).to_have_attribute('value','13')
    select.click()
    expect(options).to_have_count(30)
    q('.g-picker-status button').click()
    expect(select).to_be_focused()
    assert 'province=' in t.url
    t.reload()
    expect(select).to_have_attribute('value','')
    expect(q('#majors,#institutions')).to_have_count(0)
    t.go_back()
    expect(select).to_have_attribute('value','13')
    if width != 320:
        # Back displays the historical choice, but cannot undo a manual clear.
        assert t.evaluate("localStorage.getItem('unirank.gaokao.provinceId')") is None
        f.open('zh',False,pku)
        expect(select).to_have_attribute('value','')
    f.limit=10
    t.reload()
    expect(q('select[name=province] option')).to_have_count(11)
    f.limit=11
    t.reload()
    expect(q('button[name=province]')).to_be_visible()
    select.click()
    expect(options).to_have_count(11)
    t.close()
    report['provinces'].append(width)
    print('picker',width,flush=True)

def manual_history(b):
    f = Fixture(b,375)
    t = f.t
    select = t.locator('[name=province]')
    def preference():
        return t.evaluate("localStorage.getItem('unirank.gaokao.provinceId')")
    def visit(params, expected, stored):
        f.open('zh',True,pku,'&year=2026'+params)
        expect(select).to_have_attribute('value', expected)
        t.wait_for_load_state('networkidle')
        assert preference() == stored, (params,preference())
    visit('&province=11', '11', None)
    select.press('Enter')
    search = t.locator('#province-panel input')
    search.fill('河南')
    search.press('Enter')
    expect(select).to_have_attribute('value','41')
    assert preference() == '41'
    t.go_back()
    expect(select).to_have_attribute('value','11')
    assert preference() == '41'
    t.go_forward()
    expect(select).to_have_attribute('value','41')
    assert preference() == '41'
    visit('&province=11', '11', '41')
    visit('', '41', '41')
    visit('&province=', '', '41')
    visit('', '41', '41')
    # A previous choice outside the current year's available provinces survives geo.
    t.evaluate("localStorage.setItem('unirank.gaokao.provinceId','31')")
    f.geo = dict(provinceId=11)
    visit('', '11', '31')
    f.open('zh',False,pku,'?year=2025')
    expect(select).to_have_attribute('value','31')
    assert preference() == '31'
    report['checks'].append('manual_preference_survives_deep_link_history_geo_reset')
    print('manual history OK',flush=True)
    t.close()


def table(b,width):
    f = Fixture(b,width)
    f.open('zh',True,'Q1432030','&year=2026&province=41#gaokao')
    t = f.t
    main = t.locator('#majors')
    q = main.locator
    expect(q('.g-row')).to_have_count(10)
    expect(q('.g-mobile').first).to_be_visible() if width<768 else expect(q('.g-mobile').first).to_be_hidden()
    layout(t, '#majors')
    for offset in [0,56]:
        t.evaluate("n=>document.documentElement.style.setProperty('--school-nav-offset',n+'px')",offset)
        q('table').evaluate("e=>scrollBy({top:e.getBoundingClientRect().top+152,behavior:'instant'})")
        assert abs(q('thead').bounding_box()['y']-offset)<1
    detail = q('th button').first
    detail.press('Enter')
    expect(q('.g-detail')).to_be_visible()
    assert 'selected=' in t.url
    detail.press('Space')
    expect(q('.g-detail')).to_have_count(0)
    rows = []
    for page in range(1,16):
        expect(q('.g-pages input')).to_have_value(str(page))
        expect(q('tr.g-row')).to_have_count(3 if page==15 else 10)
        rows.extend(q('tr.g-row').evaluate_all("""trs=>trs.map(tr=>{
            const a=tr.querySelector('th').cloneNode(true),small=a.querySelector('small')
            small.remove()
            return [a.textContent.trim(),small.textContent.trim(),...Array.from(tr.querySelectorAll('td'),e=>e.textContent.trim()),tr.nextElementSibling.textContent.trim()]
        })"""))
        if page<15:
            q('.g-pages button').last.click()
    expect(q('.g-pages button').last).to_be_disabled()
    assert len(rows)==143 and rows[0][4:6]==['655','3,911']
    report['majors'][width] = rows
    q('input[type=search]').fill(rows[0][0])
    expect(q('tr.g-row').first).to_be_visible()
    expect(q('.g-pages')).to_have_count(0)
    assert q('thead').evaluate('e=>getComputedStyle(e).position')=='static'
    assert 'majorPage=' not in t.url
    t.close()
    print('table',width,flush=True)


if __name__ == '__main__':
    with sync_playwright() as p:
        b=p.chromium.launch(channel=stats.args.channel)
        try:
            manual_history(b)
            for width in (320,375,1440):
                picker(b,width)
                table(b,width)
            assert report['majors'][320] == report['majors'][375] == report['majors'][1440]
            updates(b)
            for lang in ['zh','en','ja']:
                for width in (320,375,1440):
                    for query in (False, True):
                        schools(b, lang, query, width)
            assert not report['errors']
        finally:
            b.close()
            if stats.args.report:
                stats.args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')

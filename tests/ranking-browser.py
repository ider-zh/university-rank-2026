"""Exercise the built ranking pages offline. Run after npm run build."""
import argparse
import json
import mimetypes
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect, sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument('--dist', type=Path, default=Path('dist'))
parser.add_argument('--channel')
parser.add_argument('--report', type=Path)
args = parser.parse_args()
root = args.dist.resolve()
host = 'http://localhost:4215'
release = json.loads(Path('src/data/catalog.json').read_text('utf8'))['release']
catalog = root / 'data' / release
subjects = json.loads((catalog / 'manifest.json').read_text('utf8'))['subjects']
ranking = json.loads((catalog / 'ranking.json').read_text('utf8'))
schools = ranking['universities']
results = dict(layouts=[], subjects=[], checks=[], errors=[])


def local(route):
    url = urlsplit(route.request.url)
    file = (root / unquote(url.path).lstrip('/')).resolve()
    if not route.request.url.startswith(host + '/') or not file.is_relative_to(root):
        return route.abort()
    if file.is_dir():
        file /= 'index.html'
    if not file.is_file():
        return route.fulfill(status=404, body='')
    mime = {'.js': 'text/javascript', '.html': 'text/html; charset=utf-8', '.css': 'text/css',
            '.json': 'application/json', '.webp': 'image/webp'}
    route.fulfill(path=file, content_type=mime.get(file.suffix, mimetypes.guess_type(str(file))[0]))


def start(browser, mobile=False):
    page = browser.new_page(viewport=dict(width=375 if mobile else 1440, height=812 if mobile else 900),
                            has_touch=mobile, is_mobile=mobile, reduced_motion='reduce', service_workers='block')
    page.set_default_timeout(10000)
    page.on('pageerror', lambda error: results['errors'].append(str(error)))
    page.route('**/*', local)
    return page


def visit(page, lang):
    page.goto(f'{host}/{lang}/#rankings', wait_until='domcontentloaded')
    expect(page.locator('.subject-trigger')).to_be_enabled()
    expect(page.locator('.ranking-entry')).to_have_count(20)


def open_subject(page, key):
    page.locator('.subject-trigger').click()
    page.locator(f'.subject-options button[value="{key}"]').click()


def first_page(page, records):
    rows = page.locator('.ranking-entry')
    expect(rows).to_have_count(len(records))
    data = rows.evaluate_all("""rows => rows.map(r => [
      r.querySelector('a').getAttribute('href'),
      Number(r.querySelector('[data-col=rank]').textContent.replace(/,/g,'')),
      r.querySelector('[data-col=score]').textContent])""")
    marks = rows.evaluate_all("""rows => rows.map(r => r.querySelector('[data-podium]')?.dataset.podium || '')""")
    assert marks == [str(n) if 1 <= n <= 3 else '' for _, n, _ in data]
    for record, (href, rank, score) in zip(records, data, strict=True):
        value = record['score'] if 'score' in record else record['sourceScore'] * 100
        assert href.endswith(('/' + record['id'] + '/', '=' + record['id'])), (record['id'], href)
        assert rank == record.get('rank', record.get('siteRank')), (record['id'], rank)
        assert score == f'{value:.2f}', (record['id'], score, value)


def layout(page, lang, width):
    mobile = width < 768
    page.set_viewport_size(dict(width=width, height=812 if mobile else 900))
    row = page.locator('.ranking-entry').first
    button = row.locator('.ranking-expand button')
    old_width = row.locator('[data-col=name]').bounding_box()['width']
    assert button.is_visible() == mobile
    if mobile:
        search, area, region, subject = page.locator(
            '.ranking-filters input, .ranking-choice select, .subject-trigger').all()
        assert area.bounding_box()['y'] == region.bounding_box()['y']
        assert search.bounding_box()['width'] == subject.bounding_box()['width']
        assert search.bounding_box()['y'] < area.bounding_box()['y'] < subject.bounding_box()['y']
        button.tap()
        expect(button).to_have_attribute('aria-expanded', 'true')
        details = page.locator('.ranking-details')
        assert details.locator('dd').all_text_contents() == [
            f"{schools[0]['metrics'][key] * 100:.2f}" for key in ('reputation', 'academic', 'financial', 'faculty', 'alumnus')]
        assert details.locator('strong').inner_text() == row.locator('[data-col=country]').text_content()
        assert abs(row.locator('[data-col=name]').bounding_box()['width'] - old_width) < 1
    else:
        assert row.locator('td:visible').count() == 10
    sizing = page.evaluate("""() => {
      const main = document.querySelector('.ranking-table');
      const first = main.querySelector('.ranking-entry');
      const score = first.querySelector('[data-col=score]');
      const surplus = e => e.scrollWidth - e.clientWidth;
      return {page:surplus(document.documentElement), table:surplus(main),
        tinted:getComputedStyle(score).backgroundColor!==getComputedStyle(first.querySelector('[data-col=rank]')).backgroundColor,
        clipped:[...main.querySelectorAll('th,td,dt,dd,.ranking-school span')].filter(e =>
          e.clientWidth > 0 && surplus(e) > 1 && !e.classList.contains('sr-only')
        ).map(e => e.textContent.slice(0,30)).slice(0,3)}
    }""")
    assert sizing['tinted'] and not sizing['clipped'] and sizing['page'] == sizing['table'] == 0, (lang, width, sizing)
    if mobile:
        button.tap()
        expect(page.locator('.ranking-details')).to_have_count(0)
    page.locator('.subject-trigger').click()
    dialog = page.locator('.subject-dialog')
    assert dialog.locator('.subject-grid button').count() == len(subjects) == 20
    assert dialog.evaluate('(e) => e.scrollWidth === e.clientWidth && e.offsetHeight <= innerHeight')
    expect(dialog.locator('[aria-pressed=true]')).to_be_focused()
    page.keyboard.press('Escape')
    expect(page.locator('.subject-trigger')).to_be_focused()
    results['layouts'].append(dict(width=width, lang=lang, nameWidth=old_width, **sizing))


def matrix(browser):
    for lang in ['zh', 'en', 'ja']:
        for mobile, widths in [(True, [320, 375, 414, 767]), (False, [768, 820, 1024, 1440])]:
            page = start(browser, mobile)
            visit(page, lang)
            first_page(page, schools[:20])
            for width in widths:
                layout(page, lang, width)
            if not mobile:
                for subject in subjects:
                    open_subject(page, subject['id'])
                    expect(page.locator('.ranking-year')).to_be_visible()
                    rows = json.loads((root / subject['url'][1:]).read_text('utf8'))['rows']
                    first_page(page, rows[:20])
                    assert str(len(rows)) in page.locator('.ranking-results [role=status]').text_content().replace(',', '')
                    results['subjects'].append(dict(locale=lang, name=subject['name'], count=len(rows), first=rows[0]['id']))
                open_subject(page, '')
                first_page(page, schools[:20])
                expect(page.locator('.ranking-year')).to_have_count(0)
            page.close()
            print('Layout and rankings', lang, widths, flush=True)

def compare(browser, mobile):
    page = start(browser, mobile)
    visit(page, 'zh')
    bar = page.locator('.compare-bar')
    panel = page.locator('#school-comparison')
    boxes = page.locator('.ranking-entry [role=checkbox]')
    if mobile:
        page.locator('.ranking-sort select').select_option('academic/desc')
        expect(page.locator('th[data-col=academic]')).to_have_attribute('aria-sort', 'descending')
        first_page(page, sorted(schools, key=lambda s: -s['metrics']['academic'])[:20])
        page.locator('.ranking-sort select').select_option('')
    else:
        page.locator('th[data-col=score] button').click()
        expect(page.locator('th[data-col=score]')).to_have_attribute('aria-sort', 'descending')
    target = boxes.first.bounding_box()
    assert target['width'] >= 40 and target['height'] >= 40
    if mobile:
        # Test the edge of the button, outside its visual 17 px square.
        boxes.first.tap(position=dict(x=4, y=5))
    else:
        boxes.first.click()
    expect(bar).to_be_in_viewport()
    assert bar.locator('ul').is_visible() != mobile
    assert panel.locator('.metric-best').count() == 0
    page.get_by_role('button', name='下一页').click()
    for index in range(3):
        boxes.nth(index).click()
    expect(bar.locator('strong')).to_have_text('4/4')
    assert bar.locator('li button').evaluate_all("els=>els.map(b=>b.value)") == [schools[i]['id'] for i in (0,20,21,22)]
    boxes.nth(3).click()
    expect(boxes.nth(3)).not_to_be_checked()
    expect(bar.locator('[role=alert]')).to_be_visible()
    page.locator('.ranking-filters input').fill('Q13371')
    expect(page.locator('.ranking-entry')).to_have_count(1)
    expect(boxes.first).to_be_checked()
    expect(panel.locator('thead th')).to_have_count(5)
    page.locator('.ranking-filters input').fill('')
    expect(page.locator('.ranking-entry')).to_have_count(20)
    open_subject(page, 'subject-8')
    expect(page.locator('.ranking-year')).to_be_visible()
    expect(bar.locator('strong')).to_have_text('4/4')
    bar.locator('.compare-jump').click()
    expect(panel.locator('h3')).to_be_focused()
    expect(panel.locator('h3')).to_be_in_viewport()
    assert bar.bounding_box()['y'] + bar.bounding_box()['height'] <= panel.bounding_box()['y']
    assert panel.locator('tbody:not(.compare-facts) tr').count() == 5
    if mobile:
        pane = panel.locator('.compare-scroll')
        edge = pane.locator('tbody th').first.bounding_box()['x']
        pane.evaluate("e=>e.scrollLeft=e.scrollWidth")
        assert abs(pane.locator('tbody th').first.bounding_box()['x'] - edge) < 1
        assert pane.evaluate("e=>e.scrollLeft>0 && document.documentElement.scrollWidth===innerWidth")
        panel.locator('thead button').last.click()
        expect(panel.locator('thead button').last).to_be_focused()
    else:
        bar.locator('li button').first.click()
        expect(bar.locator('li button').first).to_be_focused()
    expect(bar.locator('strong')).to_have_text('3/4')
    expect(bar.locator('[role=alert]')).to_have_count(0)
    panel.locator('.compare-heading button').click()
    expect(bar).to_have_count(0)
    expect(panel).to_have_count(0)
    assert page.evaluate("()=>document.activeElement.closest('.ranking-table')!==null")
    page.locator('#rankings > div:first-child button').click()
    first_page(page, schools[:20])
    results['checks'].append('compare_mobile' if mobile else 'compare_desktop')
    page.close()


def missing_and_tied(browser):
    page = start(browser, True)
    data = json.loads(json.dumps(ranking))
    metrics = [dict(reputation=0.6, academic=0, financial=None, faculty=0.6),
               dict(reputation=0.6, academic=0, financial=0.2, faculty=0.1),
               dict(reputation=None, academic=None, financial=0, faculty=0.7)]
    for school, example in zip(data['universities'], metrics):
        school['metrics'] = example
    page.route('**/ranking.json', lambda route: route.fulfill(json=data))
    page.route('**/media/**', lambda route: route.fulfill(status=404, body=''))
    visit(page, 'en')
    for index in range(3):
        page.locator('.ranking-entry [role=checkbox]').nth(index).click()
    page.locator('.compare-jump').click()
    panel = page.locator('#school-comparison')
    expect(panel.locator('thead img')).to_have_count(0)
    rows = panel.locator('tbody:not(.compare-facts) tr')
    assert rows.count() == 4
    assert [row.locator('.metric-best').count() for row in rows.all()] == [2,2,1,1]
    assert rows.first.locator('td').last.inner_text() == '—'
    assert '0.00' in rows.nth(1).locator('.metric-best').first.inner_text()
    assert rows.nth(2).locator('td').first.inner_text() == '—'
    assert '70.00' in rows.nth(3).locator('.metric-best').inner_text()
    page.locator('thead button[value="Q13371"]').click()
    expect(rows.first.locator('.metric-best')).to_have_count(0)
    results['checks'].append('missing_and_tied')
    page.close()

def recovery(browser):
    page = start(browser)
    wrong = json.loads((root / subjects[6]['url'][1:]).read_text('utf8'))
    wrong['name'] = subjects[7]['name']
    page.route('**/subject-7.json', lambda route: route.fulfill(json=wrong), times=1)
    visit(page, 'ja')
    page.locator('.subject-trigger').focus()
    page.keyboard.press('Enter')
    page.keyboard.press('ArrowDown')
    expect(page.locator('.subject-options button[value=subject-1]')).to_be_focused()
    page.keyboard.press('End')
    expect(page.locator('.subject-options button[value=subject-20]')).to_be_focused()
    page.keyboard.press('Escape')
    open_subject(page, 'subject-7')
    expect(page.locator('.ranking-entry')).to_have_count(0)
    page.get_by_role('button', name='分野別ランキングを再読み込み').click()
    expect(page.locator('.ranking-year')).to_be_visible()
    first_page(page, json.loads((root / subjects[6]['url'][1:]).read_text('utf8'))['rows'][:20])
    # Delay an already downloaded response past a subsequent choice.
    page.evaluate("""() => {
      const orig=window.fetch;
      window.fetch=async (...args)=>{
        const r=await orig(...args);
        if (String(args[0]).endsWith('/subject-8.json')) {
          const data=await r.json();
          return {ok:true,json:()=>new Promise(resolve=>window.late=()=>resolve(data))};
        }
        return r;
      };
    }""")
    open_subject(page, 'subject-8')
    page.wait_for_function('()=>!!window.late')
    expect(page.locator('.ranking-entry')).to_have_count(0)
    open_subject(page, 'subject-7')
    expect(page.locator('.ranking-year')).to_be_visible()
    page.evaluate('''async()=>{window.late(); await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))}''')
    first_page(page, json.loads((root / subjects[6]['url'][1:]).read_text('utf8'))['rows'][:20])
    page.locator('.subject-trigger').click()
    expect(page.locator('.subject-options button[value=subject-7]')).to_be_focused()
    page.mouse.click(4, 4)
    expect(page.locator('.subject-dialog')).not_to_be_visible()
    results['checks'].append('keyboard_retry_and_late_response')
    page.close()


def filters_and_weights(browser):
    page = start(browser, True)
    visit(page, 'zh')
    page.locator('.weight-panel summary').click()
    page.locator('.weight-panel input[type=number]').first.fill('100')
    expect(page.locator('th[data-col=rank]')).to_contain_text('自定义名次')
    scores = page.locator('td[data-col=score]').all_text_contents()
    assert scores != [f"{s['sourceScore'] * 100:.2f}" for s in schools[:20]]
    open_subject(page, 'subject-7')
    expect(page.locator('.ranking-year')).to_be_visible()
    assert page.locator('th[data-col=score]').text_content().startswith('学科得分')
    page.locator('.ranking-expand button').first.tap()
    expect(page.locator('.ranking-details p')).to_have_text('综合榜五维')
    open_subject(page, '')
    assert page.locator('td[data-col=score]').all_text_contents() == scores
    page.locator('#rankings > div:first-child button').click()
    page.locator('.ranking-filters select').last.select_option('CN')
    first_page(page, [s for s in schools if s['countryCode'] == 'CN'][:20])
    page.locator('.ranking-filters input').fill('no-such-school-for-this-test')
    expect(page.locator('.ranking-entry')).to_have_count(0)
    page.locator('#rankings > div:first-child button').click()
    first_page(page, schools[:20])
    results['checks'].append('country_empty_and_custom_weights')
    page.close()



def admissions_routes(browser):
    # The ranking search exposes mainland admissions shortcuts only in Chinese.
    page = start(browser, True)
    requests = []
    page.on('request', lambda r: requests.append(urlsplit(r.url).path))
    for lang in ['en', 'ja', 'zh']:
        requests.clear()
        page.goto(f'{host}/{lang}/?province=22#rankings', wait_until='domcontentloaded')
        search = page.locator('.ranking-filters input')
        expect(search).to_be_enabled()
        search.fill('清华大学')
        matches = [s for s in schools if '清华大学' in s['names']['zh']]
        expect(page.locator('.ranking-entry')).to_have_count(len(matches))
        first_page(page, matches)
        shortcuts = page.locator('#rankings aside a')
        if lang != 'zh':
            expect(shortcuts).to_have_count(0)
            assert '/data/admissions-schools.json' not in requests
            continue
        expect(shortcuts.first).to_have_attribute('href', '/zh/university/Q16955/?province=22#gaokao')
        search.fill('哈尔滨工业大学')
        expect(shortcuts).to_have_count(3)
        campus = shortcuts.filter(has_text='威海')
        expect(campus).to_have_attribute('href', '/zh/university/?school=1457&province=22#gaokao')
        campus.click()
        expect(page.locator('#institutions')).to_contain_text('哈尔滨工业大学（威海）')
        assert 'school=1457' in page.url
    results['checks'].append('admissions_routes')
    page.close()


def regions(browser):
    page = start(browser, True)
    visit(page, 'zh')
    area, country = page.locator('.ranking-choice select').all()
    shortcuts = country.locator('optgroup:first-of-type option')
    codes = sorted({s['countryCode'] for s in schools if s['countryCode']})

    def history(want):
        expect(shortcuts).to_have_count(len(want))
        assert shortcuts.evaluate_all("nodes => nodes.map(o=>o.value.slice(7))") == want

    history([])
    for code in ('CN', 'US', 'JP', 'GB', 'JP', ''):
        country.select_option(code)
    history(['JP', 'GB', 'US'])
    assert sorted(country.locator('optgroup').last.locator('option').evaluate_all(
        'nodes => nodes.map(o=>o.value)')) == codes
    visit(page, 'en')
    expect(shortcuts).to_have_text(['Japan', 'United Kingdom', 'United States'])
    area.select_option('Asia')
    history(['JP'])
    assert not country.locator('option[value=US]').count()
    country.select_option('recent:JP')
    first_page(page, [s for s in schools if s['countryCode'] == 'JP'][:20])
    area.select_option('')
    expect(country).to_have_value('')
    history(['JP', 'GB', 'US'])
    if page.evaluate("CSS.supports('appearance: base-select')"):
        country.evaluate("e=>e.scrollIntoView({block:'center'})")
        country.tap()
        expect(shortcuts.last).to_be_in_viewport()
        shortcuts.last.tap()
    else:
        country.select_option('recent:US')
    history(['US', 'JP', 'GB'])
    visit(page, 'ja')
    expect(shortcuts).to_have_text(['アメリカ合衆国', '日本', 'イギリス'])
    key = 'unirank.recentRegions.v1'
    for stored, want in [('bad JSON', []), ('{}', []), ('["ZZ",0,"jp","JP","JP",null,"CN",{}]', ['JP', 'CN'])]:
        page.evaluate('([k,s])=>localStorage.setItem(k,s)', [key, stored])
        page.reload(wait_until='domcontentloaded')
        expect(country).to_be_enabled()
        history(want)
    page.add_init_script("""Object.defineProperty(window,'localStorage',{get(){throw new Error('disabled')}})""")
    visit(page, 'zh')
    country.select_option('JP')
    history(['JP'])
    area.select_option('Americas')
    history([])
    area.select_option('')
    history(['JP'])
    page.close()
    results['checks'].append('recent_locales_continent_dirty_disabled')


def paging(browser, mobile):
    page = start(browser, mobile)
    visit(page, 'en')
    if mobile:
        page.set_viewport_size(dict(width=320, height=680))
    pager = page.locator('.ranking-pages')
    number = pager.locator('input')
    submit = pager.locator('button[type=submit]')
    arrows = pager.locator('.ranking-pages-row > button')
    assert pager.locator('.ranking-neighbors').is_visible() != mobile
    expect(arrows.first).to_be_disabled()
    for i in range(5):
        page.locator('.ranking-entry [role=checkbox]').nth(i).click()
    expect(page.locator('.compare-notice')).to_be_visible()
    for value in ('', '0', '51', '-1', '2.7', '2e1', 'abc'):
        number.fill(value)
        number.press('Enter')
        expect(number).to_be_focused()
        expect(pager.get_by_role('alert')).to_be_visible()
        first_page(page, schools[:20])
    number.fill('５０')
    if mobile:
        submit.tap()
    else:
        number.press('Enter')
    expect(page.locator('.ranking-table')).to_be_focused()
    expect(page.locator('.ranking-entry').first).to_be_in_viewport()
    first_page(page, schools[-20:])
    expect(arrows.last).to_be_disabled()
    expect(number).to_have_value('50')
    pager.evaluate("e=>e.scrollIntoView({block:'center'})")
    box = pager.bounding_box()
    assert box['y'] + box['height'] < page.locator('.compare-notice').bounding_box()['y']
    if mobile:
        arrows.first.tap()
    else:
        expect(pager.locator('[aria-current=page]')).to_have_text('50')
        pager.get_by_role('button', name='Page 49').click()
    first_page(page, schools[-40:-20])
    expect(page.locator('[data-podium]')).to_have_count(0)
    number.fill('47')
    page.get_by_role('combobox', name='Rows per page').select_option('100')
    expect(number).to_have_value('1')
    first_page(page, schools[:100])
    number.fill('10')
    number.press('Enter')
    first_page(page, schools[-100:])
    search = page.locator('.ranking-filters input')
    search.fill('Q13371')
    expect(number).to_have_value('1')
    expect(number).to_be_disabled()
    search.fill('no-such-id')
    expect(number).to_have_value('0')
    expect(submit).to_be_disabled()
    search.fill('')
    expect(number).to_have_value('1')
    expect(page.locator('.compare-count strong')).to_have_text('4/4')
    page.close()
    results['checks'].append('paging_' + ('touch' if mobile else 'keyboard'))


def podium_and_weights(browser):
    page = start(browser, True)
    visit(page, 'en')
    panel = page.locator('.weight-panel')
    panel.locator('summary').tap()
    expect(panel.locator('.weight-icon')).to_have_count(5)
    panel.get_by_role('checkbox').first.press('Space')
    expect(panel.locator('input[type=number]').first).to_be_disabled()
    panel.get_by_role('checkbox').first.press('Space')
    slider = panel.get_by_role('slider').first
    slider.press('ArrowRight')
    expect(panel.locator('input[type=number]').first).to_have_value('26')
    expect(panel.locator('p').first).to_have_text('25.7%')
    expect(page.locator('[data-podium]')).to_have_text(['1', '2', '3'])
    page.locator('.ranking-sort select').select_option('rank/desc')
    expect(page.locator('[data-podium]')).to_have_count(0)
    page.locator('.ranking-pages input').fill('50')
    page.locator('.ranking-pages input').press('Enter')
    expect(page.locator('[data-podium]')).to_have_text(['3', '2', '1'])
    page.close()
    results['checks'].append('custom_podium_slider_reverse')


def comparison_link(browser, lang, mobile):
    page = start(browser, mobile)
    if mobile:
        page.set_viewport_size(dict(width=320, height=510))
    page.add_init_script("""Object.defineProperty(navigator,'clipboard',{value:{
      writeText:async value=>{if(window.blockCopy)throw Error('denied');window.copied=value}
    }})""")
    prefix = f'{host}/{lang}/'
    page.goto(prefix + '?university=Harvard&province=22&private=test#rankings')
    expect(page.locator('.subject-trigger')).to_be_enabled()
    page.locator('.ranking-filters input').fill('')
    expect(page.locator('.ranking-entry')).to_have_count(20)
    ids = ['Q16952', 'Q13371', 'Q41506', 'Q49088']
    for i in (14, 0, 1, 2):
        page.locator('.ranking-entry [role=checkbox]').nth(i).click()
    page.locator('.weight-panel summary').click()
    page.locator('.weight-panel input[type=number]').first.fill('87')
    expected = [next(u for u in schools if u['id'] == k) for k in ids]

    def facts():
        rows = page.locator('.compare-facts tr')
        expect(rows).to_have_count(3)
        assert rows.nth(1).locator('td').all_text_contents() == [str(s['siteRank']) for s in expected]
        assert rows.nth(2).locator('td').all_text_contents() == [f"{s['sourceScore']*100:.2f}" for s in expected]
        assert rows.first.locator('td').first.inner_text() != rows.first.locator('td').last.inner_text()

    facts()
    open_subject(page, 'subject-7')
    expect(page.locator('.ranking-year')).to_be_visible()
    facts()
    page.locator('.compare-jump').click()
    copy = page.locator('.comparison-link button')
    copy.press('Enter')
    url = prefix + '?compare=' + ','.join(ids) + '#school-comparison'
    assert page.evaluate('window.copied') == url
    expect(page.locator('.comparison-link [role=status]')).not_to_be_empty()
    page.evaluate('window.blockCopy=true')
    copy.click()
    field = page.locator('.comparison-link textarea')
    expect(field).to_be_focused()
    expect(field).to_have_value(url)
    assert field.evaluate('e=>e.readOnly&&e.selectionStart===0&&e.selectionEnd===e.value.length')
    # A fresh link has neither the filters nor the private history of the previous visit.
    page.goto(url.replace('Q16952,', 'bad,Q999999999999,Q16952,Q16952,').replace('#', ',Q49108#'))
    expect(page.locator('#compare-title')).to_be_focused()
    expect(page.locator('#compare-title')).to_be_in_viewport()
    facts()
    expect(page.locator('.ranking-filters input')).to_have_value('')
    assert not page.locator('.ranking-year').count()
    page.locator('.compare-scroll thead button').first.click()
    expect(field).to_have_count(0)
    page.reload()
    expect(page.locator('.compare-count strong')).to_have_text('3/4')
    # Cold restoration must wait for the selected columns, including an off-screen link.
    link = page.locator('.compare-school').last
    link.evaluate("e=>e.scrollIntoView({block:'center',inline:'center'})")
    pane = page.locator('.compare-scroll')
    left = pane.evaluate("e=>e.scrollLeft")
    link.press('Enter')
    page.wait_for_url(prefix + 'university/?id=Q49088')
    page.go_back()
    expect(link).to_be_focused()
    expect(page.locator('.compare-count strong')).to_have_text('3/4')
    assert abs(pane.evaluate("e=>e.scrollLeft") - left) < 2
    page.locator('.compare-heading button').click()
    page.reload()
    expect(page.locator('.subject-trigger')).to_be_enabled()
    expect(page.locator('.compare-bar')).to_have_count(0)
    page.goto(prefix + '?compare=wrong,Q0#school-comparison')
    expect(page.locator('.subject-trigger')).to_be_enabled()
    expect(page.locator('.compare-bar')).to_have_count(0)
    page.close()
    results['checks'].append('share_' + lang)


def list_navigation(browser, lang, mobile):
    page = start(browser, mobile)
    if mobile:
        page.set_viewport_size(dict(width=320, height=430))
    page.goto(f'{host}/{lang}/')
    expect(page.locator('.subject-trigger')).to_be_enabled()
    entry = page.locator('.editorial-link')
    expect(entry).to_be_in_viewport(ratio=1)
    expect(page.locator('.cover-story img')).to_be_visible()
    if mobile:
        entry.tap()
    else:
        entry.press('Enter')
    expect(page.locator('#rankings')).to_be_focused()
    expect(page.locator('#rankings-title')).to_be_in_viewport()
    page.locator('.ranking-entry [role=checkbox]').first.click()
    page.locator('.ranking-filters input').fill('University')
    page.locator('.ranking-choice select').first.select_option('Americas')
    page.locator('.ranking-choice select').last.select_option('US')
    page.locator('.weight-panel summary').click()
    page.locator('.weight-panel input[type=number]').first.fill('33')
    page.locator('.weight-panel [role=checkbox]').last.click()
    if mobile:
        page.locator('.ranking-sort select').select_option('score/asc')
    else:
        page.locator('th[data-col=score] button').click()
    number = page.locator('.ranking-pages input')
    number.fill('3')
    number.press('Enter')
    target = page.locator('.ranking-school').nth(9)
    href = target.get_attribute('href')
    assert '?id=' in href, href
    target.evaluate("e=>e.scrollIntoView({block:'center'})")
    top = target.bounding_box()['y']
    if mobile:
        target.tap()
    else:
        target.press('Enter')
    page.wait_for_url(host + href)

    def restored():
        expect(page.locator('.subject-trigger')).to_be_enabled()
        expect(target).to_be_focused()
        expect(target).to_have_attribute('href', href)
        expect(number).to_have_value('3')
        expect(page.locator('.ranking-filters input')).to_have_value('University')
        expect(page.locator('.ranking-choice select').first).to_have_value('Americas')
        expect(page.locator('.weight-panel input[type=number]').first).to_have_value('33')
        expect(page.locator('.weight-panel [role=checkbox]').last).not_to_be_checked()
        expect(page.locator('.compare-count strong')).to_have_text('1/4')
        assert abs(target.bounding_box()['y'] - top) < 3
        assert 'University' not in page.url and 'US' not in page.url

    page.go_back()
    restored()
    page.go_forward()
    page.wait_for_url(host + href)
    page.locator('main > a[href$="#rankings"]').click()
    restored()
    page.locator('#rankings > div:first-child button').click()
    open_subject(page, 'subject-5')
    expect(page.locator('.ranking-year')).to_be_visible()
    school = page.locator('.ranking-school[href$="/Q41506/"]')
    school.click()
    page.wait_for_url(f'{host}/{lang}/university/Q41506/')
    page.go_back()
    expect(page.locator('.ranking-year')).to_be_visible()
    expect(school).to_be_focused()
    page.close()
    results['checks'].append('navigation_' + lang)


def empty_retry(browser):
    page = start(browser, True)
    page.route('**/ranking.json', lambda r: r.fulfill(status=503, body=''), times=1)
    page.goto(host + '/en/?university=Harvard#rankings')
    search = page.locator('.ranking-filters input')
    retry = page.get_by_role('button', name='Retry', exact=True)
    expect(retry).to_be_visible()
    expect(page.locator('.ranking-empty')).to_have_count(0)
    expect(search).to_have_value('Harvard')
    retry.click()
    expect(search).to_be_enabled()
    expect(page.locator('.ranking-entry').first).to_contain_text('Harvard')
    page.locator('.ranking-entry [role=checkbox]').first.click()
    page.locator('.ranking-choice select').last.select_option('JP')
    expect(page.locator('.ranking-empty')).to_be_visible()
    page.route('**/subject-5.json', lambda r: r.fulfill(status=503, body=''), times=1)
    open_subject(page, 'subject-5')
    subject_retry = page.get_by_role('button', name='Retry subject')
    expect(subject_retry).to_be_visible()
    expect(page.locator('.ranking-empty')).to_have_count(0)
    subject_retry.tap()
    expect(page.locator('.ranking-year')).to_be_visible()
    expect(search).to_have_value('Harvard')
    page.locator('.ranking-empty button').press('Enter')
    expect(search).to_be_focused()
    expect(search).to_have_value('')
    expect(page.locator('.ranking-entry')).to_have_count(20)
    expect(page.locator('.compare-count strong')).to_have_text('1/4')
    assert 'university=' not in page.url
    page.reload()
    expect(page.locator('.ranking-year')).to_be_visible()
    expect(search).to_have_value('')
    page.close()
    results['checks'].append('empty_clear_and_retry')


if __name__ == '__main__':
    with sync_playwright() as playwright:
        chrome = playwright.chromium.launch(channel=args.channel)
        try:
            empty_retry(chrome)
            for lang in ['zh', 'en', 'ja']:
                comparison_link(chrome, lang, lang != 'en')
                list_navigation(chrome, lang, lang != 'en')
            regions(chrome)
            paging(chrome, True)
            paging(chrome, False)
            podium_and_weights(chrome)
            matrix(chrome)
            compare(chrome, True)
            compare(chrome, False)
            missing_and_tied(chrome)
            recovery(chrome)
            filters_and_weights(chrome)
            admissions_routes(chrome)
            assert not results['errors'], results['errors']
            print('Passed', len(results['layouts']), 'layouts,', len(results['subjects']), 'subject rankings,', results['checks'])
        finally:
            chrome.close()
            if args.report:
                args.report.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf8')

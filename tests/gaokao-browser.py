"""Exercise the static site with the optional local Python Playwright installation."""
import argparse
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from playwright.sync_api import sync_playwright, expect


class Handler(SimpleHTTPRequestHandler):
    def copyfile(self, source, outputfile):
        try:
            super().copyfile(source, outputfile)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass  # The browser cancels in-flight requests on navigation.

    def log_message(self, *_):
        pass


parser = argparse.ArgumentParser()
parser.add_argument('--channel')
parser.add_argument('--matrix', action='store_true', help='Check every bound code and both profile languages')
parser.add_argument('--dist', default='dist')
parser.add_argument('--screenshots', type=Path)
args = parser.parse_args()
if args.screenshots:
    args.screenshots.mkdir(exist_ok=True, parents=True)
viewports = [(390, 844), (768, 1024), (1440, 900)]
server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Handler, directory=args.dist))
Thread(target=server.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}'
school = '/zh/gaokao/school/?province=22&school=140&subject=物理类&batch=本科批'


def capture(page, name):
    page.evaluate('document.fonts.ready')
    widths = page.evaluate('''() => [innerWidth,document.documentElement.scrollWidth,
        ...Array.from(document.querySelectorAll(".g-table"),t=>t.getBoundingClientRect().right)]''')
    assert max(widths) <= widths[0] + 1, (name, widths)
    for header in page.locator('.g-number').all():
        expect(header).to_be_visible()
    if args.screenshots:
        page.screenshot(path=args.screenshots / f'{name}.png', animations='disabled')
    print(name, widths)


def visit(path):
    print('Visit', path)
    page.goto(base + path)
    page.wait_for_selector('astro-island:not([ssr])', state='attached')


def align(selector):
    page.locator(selector).first.evaluate("node=>node.scrollIntoView({behavior:'instant',block:'start'})")


def check_bindings():
    def data(path):
        return json.loads(Path(path).read_text(encoding='utf-8'))

    sample = data('src/data/release.json')['release']
    catalog = data('src/data/catalog.json')['release']
    directory = Path(args.dist) / 'data'
    featured = {u['id'] for u in data(directory / sample / 'ranking/core.json')['universities']}
    links = data('src/data/gaokao-links.json')
    assert len(links) == 27
    for lang in ('zh', 'en'):
        visit(f'/{lang}/#rankings')
        search = page.locator('.ranking-filters input')
        for link in links:
            qid, code = link['qid'], link['school_id']
            target = f'/{lang}/university/' + (f'{qid}/' if qid in featured else f'?id={qid}')
            search.fill(str(code))
            expect(page.locator('#rankings aside a').first).to_have_attribute('href', target + '#gaokao')
        for link in links:
            qid, code = link['qid'], link['school_id']
            profile = data(directory / catalog / 'universities' / f'{qid}.json')['profiles'][lang]
            target = f'/{lang}/university/' + (f'{qid}/' if qid in featured else f'?id={qid}')
            for entry in ('university', 'gaokao/school'):
                page.goto(f'{base}/{lang}/{entry}/?school={code}&year=2025')
                expect(page.locator('.school-cover h1')).to_have_text(profile['name'])
                expect(page.locator('#infobox-heading')).to_be_visible()
                expect(page.locator('#gaokao select[name=year]')).to_have_value('2025')
                expect(page.locator('#gaokao .g-top small')).to_have_text(link['title'])
                expect(page.locator('#news')).to_be_visible()
                assert page.url == base + target + ('?' if qid in featured else '&') + 'year=2025#gaokao', page.url
                assert page.locator('[data-alumni]').count() == int(qid in featured)
            print('Verified search, code and legacy', lang, code, qid)


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(channel=args.channel)
    page = browser.new_page(reduced_motion='reduce')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.set_default_timeout(12000)
    requests = []
    page.on('request', lambda request: requests.append(request.url))

    def news(route):
        qid = route.request.url.split('/')[-2]
        route.fulfill(headers={'Access-Control-Allow-Origin': '*'}, json=dict(
            schemaVersion=1, entityId=qid, updatedAt='2025-12-01T00:00:00Z',
            items=[dict(title='University news', source='Campus', sourceType='official',
                        language='en', publishedAt='2025-11-11T00:00:00Z', url='https://example.org/article')]))

    page.route('**/api/v1/schools/*/news', news)
    if args.matrix:
        check_bindings()
    for width, height in viewports:
        page.set_viewport_size(dict(width=width, height=height))
        requests.clear()
        visit('/zh/university/Q16955/')
        expect(page.locator('.school-cover h1')).to_have_text('清华大学')
        expect(page.locator('#news')).to_contain_text('University news')
        expect(page.locator('.school-cover > img')).to_be_visible()
        expect(page.locator('#gallery')).to_be_visible()
        if width == 1440:
            assert page.evaluate('scrollY') == 0
            capture(page, '1440-integrated')
            page.locator('#gallery [aria-haspopup=dialog]').click()
            expect(page.locator('#gallery dialog')).to_be_visible()
            page.keyboard.press('Escape')
            expect(page.locator('#gallery dialog')).not_to_be_visible()
        expect(page.locator('#gaokao select[name=province] option')).to_have_count(25)
        assert not any(url.endswith('/22.json') for url in requests)
        assert not page.locator('a[href*="/gaokao/"]').count()
        page.locator('select[name=province]').select_option('22')
        expect(page.locator('#institutions .g-row')).to_have_count(8)
        expect(page.locator('#majors h3')).to_contain_text('23')
        page.locator('#majors .g-pages button').last.click()
        assert 'majorPage=2' in page.url
        page.locator('select[name=subject]').select_option(label='物理类')
        page.locator('select[name=batch]').select_option(label='本科批')
        page.locator('#majors input[type=search]').fill('计算机类')
        page.locator('#majors tbody').filter(has_text='026').locator('button').first.click()
        expect(page.locator('.g-detail')).to_contain_text('696')
        expect(page.locator('.g-detail')).to_contain_text('53')
        expect(page.locator('#majors')).to_contain_text('707')
        assert 'majorPage=' not in page.url and '/university/Q16955/' in page.url
        page.reload()
        expect(page.locator('.g-detail')).to_contain_text('696')
        align('#gaokao')
        capture(page, f'{width}-tsinghua')
        if width == 390:
            align('#majors')
            capture(page, '390-major')
        page.locator('[data-locale-switch]').click()
        expect(page.locator('.g-detail')).to_contain_text('696')
        expect(page.locator('#g-heading')).to_have_text('Gaokao admission scores')
        expect(page.locator('#majors h3 small')).to_have_text('1 record')
        page.locator('#gaokao a[hreflang=ja]').click()
        expect(page.locator('.g-detail')).to_contain_text('696')
        expect(page.locator('#g-heading')).to_contain_text('合格最低点')
        page.locator('select[name=year]').select_option('2025')
        expect(page.locator('select[name=province]')).to_have_value('')
        page.locator('select[name=province]').select_option('22')
        expect(page.locator('#majors')).to_contain_text('716')
        assert not page.locator('.g-detail,.g-trend').count()
        align('#gaokao')
        capture(page, f'{width}-ja-2025')
        page.go_back()
        expect(page.locator('#institutions')).to_have_count(0)
        page.go_back()
        expect(page.locator('.g-detail')).to_contain_text('696')
        visit('/en/university/?id=Q16952&province=22&school=140#gaokao')
        expect(page.locator('#institutions .g-row')).to_have_count(6)
        expect(page.locator('#institutions')).not_to_contain_text('清华大学')
        expect(page.locator('#majors')).to_contain_text('710')
        expect(page.locator('#news')).to_be_visible()
        align('#gaokao')
        capture(page, f'{width}-peking')
        visit('/zh/university/Q16952/?province=22')
        expect(page.locator('#institutions')).to_contain_text('北京大学')
        expect(page.locator('#majors h3')).to_contain_text('28')
    page.set_viewport_size(dict(width=1440, height=900))
    for code, title, count in [(34, '哈尔滨工业大学', 11), (1457, '哈尔滨工业大学（威海）', 5),
                                (3255, '哈尔滨工业大学（深圳）', 3), (1217, '北京大学医学部', 3),
                                (1220, '香港中文大学', 2), (1221, '香港城市大学', 2)]:
        visit(f'/zh/gaokao/school/?school={code}&province=22')
        expect(page.locator('#institutions h3')).to_contain_text(f'{count} 条记录')
        assert '/university/' in page.url
        assert set(page.locator('#institutions tbody th').all_text_contents()) == {title}
        if code == 34:
            expect(page.locator('.g-campus a')).to_have_count(2)
            expect(page.locator('.g-campus a').first).to_have_attribute('href', '/zh/university/?school=1457#gaokao')
        if code == 1221:
            expect(page.locator('select[name=year]')).to_have_value('2025')
        if code in (34, 1457):
            align('#gaokao')
            capture(page, f'campus-{code}')
    visit(school + '&q=计算机类')
    expect(page.locator('#majors')).to_contain_text('707')
    expect(page.locator('#gallery')).to_be_visible()
    assert abs(page.locator('#gaokao').bounding_box()['y']) < 80
    assert '/university/Q16955/' in page.url and 'batch=' in page.url and 'subject=' in page.url
    expect(page.locator('[data-alumni]')).to_have_count(1)
    visit('/zh/university/?id=Q16955&province=22')
    expect(page.locator('#majors')).to_contain_text('707')
    page.evaluate("""() => { history.pushState(null,'','?id=Q16952'); dispatchEvent(new PopStateEvent('popstate')) }""")
    expect(page.locator('h1')).to_have_text('北京大学')
    expect(page.locator('select[name=province]')).to_have_value('')
    assert not page.locator('#majors').count()
    visit('/zh/gaokao/school/?province=45&school=420&subject=物理类&batch=本科提前批')
    expect(page.locator('#institutions .g-row').filter(has_text='608').first.locator('td:last-child')).to_have_text('—')
    visit('/zh/gaokao/school/?province=41&school=1047&q=生物技术')
    row = page.locator('#majors tbody').filter(has_text='493').filter(has_text='04')
    expect(row).to_have_count(1)
    if row.locator('button').count():
        row.locator('button').click()
        expect(page.locator('.g-detail')).not_to_contain_text('关联专业组线')
    visit('/zh/gaokao/school/?province=11&school=100')
    expect(page.locator('#institutions')).to_be_visible()
    expect(page.locator('#majors')).to_have_count(0)
    url = '**/data/gaokao-2026/22.json'
    page.route(url, lambda route: route.fulfill(status=503))
    visit('/zh/university/Q16955/?province=22')
    expect(page.locator('#gaokao [role=alert]')).to_be_visible()
    page.unroute(url)
    page.locator('#gaokao [role=alert] button').click()
    expect(page.locator('#institutions .g-row')).to_have_count(8)
    page.locator('.g-search input').fill('不存在的检索词')
    expect(page.locator('#majors')).to_contain_text('请调整筛选条件')
    requests.clear()
    for path in ('/zh/university/Q34433/', '/zh/university/?id=Q309350&school=37&province=22'):
        visit(path)
        expect(page.locator('#news')).to_be_visible()
        expect(page.locator('#gaokao')).to_have_count(0)
    assert not any('/data/gaokao-' in url for url in requests)
    visit('/zh/gaokao/?province=22')
    assert '/gaokao/' not in page.url
    page.locator('.ranking-filters input').fill('哈尔滨工业大学')
    expect(page.locator('#rankings aside a')).to_have_count(3)
    page.locator('#rankings aside a').filter(has_text='威海').click()
    expect(page.locator('#institutions')).to_contain_text('哈尔滨工业大学（威海）')
    assert 'school=1457' in page.url
    visit('/zh/university/Q16955/?province=22#news')
    expect(page.locator('#news')).to_be_visible()
    expect(page.locator('#institutions .g-row')).to_have_count(8)
    expect(page.locator('[data-locale-switch]')).to_have_attribute('href', base + '/en/university/Q16955/?province=22#news')
    visit('/zh/university/?id=Q632558&province=22')
    expect(page.locator('#institutions h3')).to_contain_text('11 条记录')
    page.locator('.g-campus a').last.click()
    expect(page.locator('h1')).to_have_text('哈尔滨工业大学（深圳）')
    expect(page.locator('select[name=province]')).to_have_value('')
    assert 'province=' not in page.url
    visit('/zh/university/?id=Q15570&province=22')
    expect(page.locator('#institutions')).to_contain_text('香港中文大学')
    expect(page.locator('#institutions')).not_to_contain_text('深圳')
    assert not any('/gaokao-trend/' in url for url in requests)
    print('Browser checks complete')
    assert not errors, errors
    browser.close()
server.shutdown()

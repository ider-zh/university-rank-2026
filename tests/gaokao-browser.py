"""Exercise the static site with the optional local Python Playwright installation."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from playwright.sync_api import sync_playwright, expect


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


parser = argparse.ArgumentParser()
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
    page.goto(base + path)
    page.wait_for_selector('astro-island:not([ssr])', state='attached')


def align(selector):
    page.locator(selector).first.evaluate("node=>node.scrollIntoView({behavior:'instant',block:'start'})")


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page(reduced_motion='reduce')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.set_default_timeout(12000)
    for width, height in viewports:
        page.set_viewport_size(dict(width=width, height=height))
        visit('/zh/gaokao/')
        expect(page.locator('.g-places a')).to_have_count(31)
        capture(page, f'{width}-directory')
        page.locator('.g-places a[href$="province=22"]').click()
        expect(page.locator('#institutions .g-row')).to_have_count(10)
        scores = page.locator('#institutions .g-score').all_text_contents()
        assert scores == sorted(scores, key=int, reverse=True)
        expect(page.locator('table caption')).to_have_count(2)
        assert not page.locator('th:not([scope])').count()
        assert not page.locator('input:not(label input),select:not(label select)').count()
        assert '计划数' not in page.locator('main').inner_text()
        page.get_by_role('combobox', name='科类').select_option(label='物理类')
        page.get_by_role('combobox', name='批次').select_option(label='本科批')
        capture(page, f'{width}-province')
        page.get_by_placeholder('搜索院校名称').fill('清华大学')
        page.locator('#institutions .g-row a').first.click()
        expect(page.locator('#institutions')).to_contain_text('696')
        assert 'school=140' in page.url and 'subject=' in page.url and 'batch=' in page.url
        capture(page, f'{width}-school')
        page.get_by_placeholder('搜索专业名或专业类').fill('计算机类')
        page.locator('#majors tbody').filter(has_text='026').locator('button').first.click()
        expect(page.locator('.g-detail')).to_contain_text('历史年份待验收')
        expect(page.locator('.g-detail')).to_contain_text('696')
        expect(page.locator('.g-detail')).to_contain_text('53')
        assert not page.locator('.g-detail svg,.g-detail canvas').count()
        page.reload()
        expect(page.locator('.g-detail')).to_contain_text('历史年份待验收')
        align('#majors')
        capture(page, f'{width}-major')
        for locale in ('en', 'ja'):
            visit(school.replace('/zh/', f'/{locale}/'))
            expect(page.locator('#majors .g-row').first).to_be_visible()
            capture(page, f'{width}-{locale}')
    page.set_viewport_size(dict(width=390, height=844))
    visit('/zh/gaokao/school/?province=45&school=420&subject=物理类&batch=本科提前批')
    missing = page.locator('#institutions .g-row').filter(has_text='608').first.locator('td:last-child')
    expect(missing).to_have_text('—')
    expect(missing.locator('span')).to_have_attribute('title', '无记录')
    align('#institutions')
    capture(page, 'missing-rank')
    visit('/zh/gaokao/?province=13')
    expect(page.locator('#majors h2')).to_contain_text('50,371')
    page.get_by_role('combobox', name='招生省').select_option('22')
    expect(page.locator('#majors h2')).to_contain_text('17,897')
    page.go_back()
    expect(page.locator('#majors h2')).to_contain_text('50,371')
    visit('/zh/gaokao/school/?province=41&school=1047&q=生物技术')
    row = page.locator('#majors tbody').filter(has_text='493').filter(has_text='04')
    expect(row).to_have_count(1)
    row.locator('button').click()
    expect(page.locator('.g-detail')).to_contain_text('未关联专业组线　—')
    align('#majors')
    capture(page, 'ambiguous')
    visit('/zh/gaokao/school/?province=11&school=100')
    expect(page.locator('#majors')).to_contain_text('该校在此招生省暂无专业线记录')
    align('#majors')
    capture(page, 'no-majors')
    visit('/zh/gaokao/?province=33&q=工商管理类')
    expect(page.locator('#majors .g-row').first).to_contain_text('工商管理类')
    page.locator('#majors .g-pages button').last.click()
    assert 'majorPage=2' in page.url
    page.get_by_placeholder('搜索专业名或专业类').fill('不存在的检索词')
    expect(page.locator('#majors')).to_contain_text('没有符合条件的记录')
    assert 'majorPage' not in page.url
    align('#majors')
    capture(page, 'no-results')
    url = '**/data/gaokao-2026/11.json'
    page.route(url, lambda route: route.fulfill(json=dict(id=11, institutions=[], majors=[], schools={}, strings=[])))
    visit('/zh/gaokao/?province=11')
    expect(page.locator('.g-message')).to_contain_text('该招生省暂无录取记录')
    capture(page, 'no-province')
    page.unroute(url)
    page.route(url, lambda route: route.fulfill(status=503))
    visit('/zh/gaokao/?province=11')
    expect(page.get_by_role('alert')).to_contain_text('请检查网络后重试')
    capture(page, 'retry')
    page.unroute(url)
    page.get_by_text('重试', exact=True).click()
    expect(page.locator('#institutions .g-row')).to_have_count(10)
    assert not errors, errors
    browser.close()
server.shutdown()

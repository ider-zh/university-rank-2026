"""Exercise appearance, mobile ranking feedback and reading controls against an offline build."""
import argparse
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit
from playwright.sync_api import sync_playwright, expect

ORIGIN = 'https://local.unirank.test'
KEY = 'unirank.appearance'


def local_files(root):
    cache = {}
    def respond(route):
        url = route.request.url
        if not url.startswith(ORIGIN + '/'):
            return route.abort()
        name = unquote(urlsplit(url).path).lstrip('/')
        if name.endswith('/'):
            name += 'index.html'
        if name not in cache:
            path = (root / name).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                return route.fulfill(status=404, body='')
            mime = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript',
                    '.svg': 'image/svg+xml', '.webp': 'image/webp',
                    '.css': 'text/css', '.json': 'application/json'}
            cache[name] = dict(body=path.read_bytes(), content_type=mime.get(path.suffix))
        return route.fulfill(**cache[name])
    return respond


def settle(t):
    t.evaluate('document.fonts.ready')
    t.evaluate('new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))')


def fits(t):
    assert t.evaluate('document.documentElement.scrollWidth <= innerWidth'), (t.url, t.viewport_size)
    # Native menus must stay inside their painted controls even if a translated
    # option is wider. A control can intrude into the gutter before the page scrolls.
    oversized = t.locator('.appearance-picker select, .ranking-choice select').evaluate_all(
        """menus=>menus.filter(menu=>{
            const r=menu.getBoundingClientRect(), box=menu.parentElement.getBoundingClientRect();
            return r.width && (r.left < box.left-1 || r.right > box.right+1 ||
                r.top < box.top-1 || r.bottom > box.bottom+1);
        }).map(menu=>menu.parentElement.className)""")
    assert not oversized, (t.url, t.viewport_size, oversized)


def ranking(t, language, width):
    t.goto(f'{ORIGIN}/{language}/', wait_until='domcontentloaded')
    expect(t.locator('html')).to_have_attribute('data-theme', 'dark')
    expect(t.locator('.locale-switch [aria-current]')).to_be_visible()
    table = t.locator('.ranking-entry')
    expect(table.first).to_be_visible()
    t.wait_for_load_state('networkidle')
    settle(t)
    fits(t)
    first = table.first
    if width < 768:
        first.locator('.ranking-expand button').click()
        numbers = t.locator('.ranking-details dd').evaluate_all(
            """els => els.map(e=>[e.textContent,parseFloat(e.querySelector('.ranking-scale span').style.width)])""")
        assert len(numbers) == 5 and all(abs(float(num) - bar) < .0051 for num, bar in numbers), numbers
        assert not t.locator('.ranking-details').evaluate('n=>n.getAnimations({subtree:true}).length')
        assert t.locator('.ranking-expand svg').first.evaluate("e=>getComputedStyle(e).transitionDuration") == '0s'
    first.locator('[role="checkbox"]').click()
    expect(t.locator('.compare-bar')).to_be_visible()
    expect(first).to_have_attribute('data-selected', 'true')
    fits(t)
    first.locator('[role="checkbox"]').click()
    expect(t.locator('.compare-bar')).to_be_hidden()
    select = t.locator('[data-appearance-select]')
    select.focus()
    select.select_option('light')
    expect(t.locator('html')).to_have_attribute('data-theme', 'light')
    select.select_option('system')
    expect(t.locator('html')).to_have_attribute('data-theme', 'dark')
    assert t.evaluate('(key)=>localStorage.getItem(key)', KEY) is None
    expect(t.locator('.site-footer a').first).to_have_attribute('href', f'/{language}/image-credits/')


def school(t, language, width):
    route = 'Q13371/' if width > 320 else '?id=Q13371'
    t.goto(f'{ORIGIN}/{language}/university/{route}', wait_until='domcontentloaded')
    expect(t.locator('.school-cover h1')).to_be_visible()
    expect(t.locator('.outcome-grid')).to_be_visible()
    t.wait_for_load_state('networkidle')
    settle(t)
    name = t.locator('.school-cover h1').inner_text()
    height = t.evaluate('document.documentElement.scrollHeight')
    fits(t)
    t.evaluate('scrollTo(0, 1940)')
    settle(t)
    header = t.locator('.masthead[data-reading]')
    expect(header).to_have_count(0)
    t.evaluate('scrollTo(0, 1630)')
    expect(header).to_have_count(1)
    expect(header.locator('.reading-title')).to_have_text(name)
    expect(header.locator('.browse-link')).to_have_attribute('href', f'/{language}/#rankings')
    expect(header.locator('[data-locale-switch]')).to_have_count(2)
    assert t.evaluate('document.documentElement.scrollHeight') == height
    assert t.evaluate('scrollY') == 1630
    fits(t)
    t.evaluate('scrollBy(0, 60)')
    expect(header).to_have_count(0)
    t.evaluate('scrollBy(0, -84)')
    expect(header).to_have_count(1)
    t.keyboard.press('Escape')
    expect(header).to_have_count(0)
    t.locator('.footer-links a[href="#page-top"]').click()
    expect(t.locator('#page-top')).to_be_in_viewport()
    assert t.evaluate('scrollY') < 2
    t.evaluate("document.documentElement.style.fontSize='32px'")
    settle(t)
    fits(t)
    t.evaluate("document.documentElement.style.fontSize=''")


def preferences(context, t):
    t.goto(ORIGIN + '/zh/')
    other = context.new_page()
    other.goto(ORIGIN + '/ja/university/Q16952/')
    other.emulate_media(color_scheme='light')
    expect(other.locator('html')).to_have_attribute('data-theme', 'light')
    t.locator('[data-appearance-select]').select_option('dark')
    expect(other.locator('[data-appearance-select]')).to_have_value('dark')
    expect(other.locator('html')).to_have_attribute('data-theme', 'dark')
    other.reload()
    expect(other.locator('[data-appearance-select]')).to_have_value('dark')
    other.locator('[data-appearance-select]').select_option('system')
    expect(t.locator('[data-appearance-select]')).to_have_value('system')
    expect(other.locator('html')).to_have_attribute('data-theme', 'light')
    expect(t.locator('html')).to_have_attribute('data-theme', 'dark')
    other.emulate_media(color_scheme='dark')
    expect(other.locator('html')).to_have_attribute('data-theme', 'dark')
    other.add_init_script("Object.defineProperty(window, 'localStorage', {get(){throw new Error('storage blocked')}})")
    other.goto(ORIGIN + '/en/university/Q13371/')
    other.locator('[data-appearance-select]').select_option('light')
    expect(other.locator('html')).to_have_attribute('data-theme', 'light')
    expect(other.locator('.school-cover h1')).to_be_visible()
    other.close()


def navigation(t):
    path = '/university/?id=Q16952&year=2026&province=11#gaokao'
    t.goto(ORIGIN + '/zh' + path)
    expect(t.locator('.g-picker-control button')).to_have_attribute('value', '11')
    for lang in ['en','ja']:
        expect(t.locator(f'a[data-locale-switch="{lang}"]')).to_have_attribute('href', '/' + lang + path)
    t.goto(ORIGIN + '/zh/university/?id=Q1432030&year=2026&province=41#gaokao')
    table = t.locator('#majors .g-table--paged')
    expect(table).to_be_visible()
    t.wait_for_load_state('networkidle')
    table.evaluate("el=>scrollTo(0,scrollY + el.getBoundingClientRect().top + 200)")
    settle(t)
    t.evaluate("scrollBy(0,-80)")
    header = t.locator('[data-reading] .masthead-inner')
    expect(header).to_be_visible()
    assert abs(header.bounding_box()['height'] - table.locator('thead').bounding_box()['y']) < 2
    t.goto(ORIGIN + '/zh/university/?id=Q581046')
    expect(t.locator('#school-introduction li').first).to_be_visible()
    more = t.locator('button[aria-controls="school-introduction"]')
    expect(more).to_have_attribute('aria-expanded','false')
    expect(t.locator('#school-introduction li')).to_have_count(2)
    more.click()
    assert t.locator('#school-introduction li').count() > 2
    fits(t)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dist', type=Path, default=Path('dist'))
    parser.add_argument('--engine', choices=['chromium', 'webkit'], default='chromium')
    parser.add_argument('--channel')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    router = local_files(args.dist.resolve())
    results = {'layouts': [], 'checks': [], 'errors': []}
    with sync_playwright() as p:
        browser = getattr(p, args.engine).launch(channel=args.channel)
        for width in [320, 375, 1440]:
            # WebKit rejects navigation before route interception in offline
            # mode. The same local-only route aborts all other origins on both.
            context = browser.new_context(viewport={'width': width, 'height': 812}, offline=args.engine != 'webkit',
                                          color_scheme='dark', reduced_motion='reduce', service_workers='block')
            context.route('**/*', router)
            context.on('weberror', lambda event: results['errors'].append(str(event.error)))
            t = context.new_page()
            t.set_default_timeout(18000)
            for lang in ['zh', 'en', 'ja']:
                ranking(t, lang, width)
                school(t, lang, width)
                results['layouts'].append(dict(language=lang, width=width))
            if width == 375:
                preferences(context, t)
                navigation(t)
                results['checks'].extend(['appearance sync', 'storage blocked', 'language links', 'sticky table', 'overview list'])
            context.close()
            print('OK', width, flush=True)
        browser.close()
    assert not results['errors'], results
    if args.report:
        args.report.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()

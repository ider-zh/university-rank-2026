"""Read-only production checks. Run after the Cloudflare release propagates."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser()
parser.add_argument('--channel')
parser.add_argument('--output', type=Path, default=Path('test-results/gaokao-live'))
args = parser.parse_args()
args.output.mkdir(exist_ok=True, parents=True)
base = 'https://www.unirank.net'
catalog = json.loads(Path('src/data/catalog.json').read_text())['release']
evidence = []
expect.set_options(timeout=30000)


def save(name, section='#gaokao', **details):
    page.locator(section).first.evaluate("el => el.scrollIntoView({behavior:'instant',block:'start'})")
    page.evaluate('document.fonts.ready')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.screenshot(path=args.output / (name + '.png'), animations='disabled')
    lines = page.locator('#gaokao')
    item = dict(name=name, url=page.url, time=datetime.now(timezone.utc).isoformat(),
                title=page.locator('h1').inner_text(), width=page.viewport_size['width'], **details)
    if lines.count():
        item.update(year=lines.locator('[name=year]').input_value(),
                    province=lines.locator('[name=province]').input_value(),
                    results=lines.locator('h3').all_text_contents(),
                    scores=lines.locator('#institutions .g-score').all_text_contents())
    evidence.append(item)
    (args.output / 'results.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf8')
    print(name, item['title'], item['url'], item.get('results'), item.get('items'))


def visit(path, qid, name, title, count, year='2026'):
    news_url = f'https://api.unirank.net/api/v1/schools/{qid}/news'
    print('Visit', path)
    with page.expect_response(news_url, timeout=60000) as response:
        page.goto(base + path, wait_until='domcontentloaded')
    news = response.value
    assert news.status == 200
    body = news.json()
    assert body['entityId'] == qid
    expect(page.locator('.school-cover h1')).to_be_visible()
    expect(page.locator('#infobox-heading')).to_be_visible()
    expect(page.locator('a[href*="/gaokao/"]')).to_have_count(0)
    current = urlsplit(page.url)
    query = parse_qs(current.query)
    assert 'school' not in query
    assert current.path.endswith('/' + qid + '/') or query['id'] == [qid]
    lang = current.path.split('/')[1]
    profile = Path('public/data') / catalog / 'universities' / (qid + '.json')
    expected = json.loads(profile.read_text(encoding='utf8'))['profiles'][lang]['name']
    expect(page.locator('h1')).to_have_text(expected)
    if body['items']:
        expect(page.locator('#news a').first).to_be_visible()
        assert page.locator('#news a').first.get_attribute('href') in [item['url'] for item in body['items']]
    else:
        expect(page.locator('#news')).to_have_count(0)
    has_photo = qid != 'Q632558'
    if has_photo:
        for css in ['.school-cover > img', '#gallery [aria-haspopup=dialog] img']:
            page.wait_for_function('s => document.querySelector(s)?.naturalWidth > 0', arg=css)
    else:
        expect(page.locator('#gallery')).to_have_count(0)
    if count:
        expect(page.locator('#gaokao .g-top small')).to_have_text(title)
        expect(page.locator('#institutions h3 small')).to_have_text(str(count) + (' records' if lang == 'en' else ' 条记录'))
        expect(page.locator('select[name=year]')).to_have_value(year)
        assert set(page.locator('#institutions tbody th').all_text_contents()) == {title}
    else:
        expect(page.locator('#gaokao')).to_have_count(0)
    save(name, '#gaokao' if count else '.school-cover', entry=base + path, qid=qid,
         newsApi=news_url, status=news.status, items=len(body['items']), gallery=has_photo,
         newsTitles=page.locator('#news a .display').all_text_contents())


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel=args.channel)
    page = browser.new_page(viewport={'width': 1440, 'height': 960}, reduced_motion='reduce')
    errors, trends = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: trends.append(r.url) if '/gaokao-trend/' in r.url else None)
    page.set_default_timeout(45000)
    visit('/zh/university/Q16955/?province=22#gaokao', 'Q16955', 'tsinghua', '清华大学', 8)
    save('tsinghua-profile', '.school-cover')
    save('tsinghua-news', '#news')
    page.locator('#gallery [aria-haspopup=dialog]').click()
    expect(page.locator('#gallery dialog')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#gallery dialog')).not_to_be_visible()
    page.locator('select[name=year]').select_option('2025')
    expect(page.locator('select[name=province]')).to_have_value('')
    page.locator('select[name=province]').select_option('22')
    expect(page.locator('#majors')).to_contain_text('716')
    save('tsinghua-2025')
    page.locator('select[name=province]').select_option('11')
    expect(page.locator('#institutions caption')).to_contain_text('北京')
    expect(page.locator('#institutions caption')).to_contain_text('2025')
    save('tsinghua-beijing')
    page.set_viewport_size({'width': 390, 'height': 844})
    old = '/zh/gaokao/school/?school=140&year=2026&province=22&subject=物理类&batch=本科批&q=计算机类'
    visit(old, 'Q16955', 'tsinghua-mobile', '清华大学', 3)
    assert page.url.startswith(base + '/zh/university/Q16955/')
    assert parse_qs(urlsplit(page.url).query) == {k:v for k,v in parse_qs(urlsplit(old).query).items() if k!='school'}
    page.locator('#majors tbody').filter(has_text='026').locator('button').first.click()
    expect(page.locator('.g-detail')).to_contain_text('696')
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('.g-detail')).to_contain_text('696')
    expect(page.locator('#majors')).to_contain_text('707')
    save('major-mobile', '#majors')
    page.locator('[data-locale-switch]').click()
    expect(page.locator('#g-heading')).to_have_text('Gaokao admission scores')
    expect(page.locator('#majors h3 small')).to_have_text('1 record')
    expect(page.locator('.g-detail')).to_contain_text('696')
    save('english-mobile')
    visit('/en/university/?school=31&province=22', 'Q16952', 'peking-en', '北京大学', 6)
    visit('/zh/university/?id=Q16952&province=22', 'Q16952', 'peking-zh', '北京大学', 6)
    expect(page.locator('#majors')).to_contain_text('710')
    visit('/zh/university/?school=34&province=22', 'Q632558', 'hit', '哈尔滨工业大学', 11)
    for code, campus, lines in [('1457', '威海', 5), ('3255', '深圳', 3)]:
        page.locator(f'.g-campus a[href*="school={code}"]').click()
        title = f'哈尔滨工业大学（{campus}）'
        expect(page.locator('h1')).to_have_text(title)
        expect(page.locator('[name=province]')).to_have_value('')
        page.locator('[name=province]').select_option('22')
        expect(page.locator('#institutions tbody')).to_have_count(lines)
        assert set(page.locator('#institutions tbody th').all_text_contents()) == {title}
        assert 'school=' + code in page.url
        save('hit-' + code)
        page.goto(base + '/zh/university/?id=Q632558')
    visit('/en/gaokao/school/?school=1220&province=22', 'Q15570', 'cuhk', '香港中文大学', 2)
    visit('/zh/university/?school=1221&province=22', 'Q787360', 'cityu', '香港城市大学', 2, '2025')
    visit('/en/university/Q34433/', 'Q34433', 'oxford', '', 0)
    page.goto(base + '/zh/gaokao/?province=22')
    page.locator('.ranking-filters input').fill('清华大学')
    result = page.locator('#rankings aside a').first
    expect(result).to_have_attribute('href','/zh/university/Q16955/?province=22#gaokao')
    result.click()
    expect(page.locator('#infobox-heading')).to_be_visible()
    expect(page.locator('#institutions tbody')).to_have_count(8)
    save('search-mobile')
    assert not errors and not trends, (errors, trends)
    browser.close()
    print('Production checks complete')

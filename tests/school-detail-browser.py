"""Exercise the built school pages with Python Playwright. All requests stay offline."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit, unquote

from playwright.sync_api import expect, sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument('--dist', type=Path, default=Path('dist'))
parser.add_argument('--channel')
parser.add_argument('--report', type=Path)
args = parser.parse_args()
root = args.dist.resolve()
host = 'http://localhost:4115'
schools = ['Q13371', 'Q16952', 'Q581046', 'Q4118834']
results = []
errors = []


def local(route):
    url = urlsplit(route.request.url)
    if not route.request.url.startswith(host + '/'):
        return route.abort()
    file = (root / unquote(url.path).lstrip('/')).resolve()
    if file.is_dir():
        file /= 'index.html'
    if not file.is_relative_to(root) or not file.is_file():
        return route.fulfill(status=404, body='')
    mime = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html; charset=utf-8',
            '.json': 'application/json', '.webp': 'image/webp'}
    route.fulfill(path=file, content_type=mime.get(file.suffix))


def start(browser, width):
    page = browser.new_page(viewport=dict(width=width, height=812 if width < 768 else 900),
                            has_touch=width < 768, reduced_motion='reduce', service_workers='block')
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/*', local)
    page.set_default_timeout(12000)
    return page


def visit(page, qid, lang='zh', query=True, fragment=''):
    route = '?id=' + qid if query else qid + '/'
    page.goto(f'{host}/{lang}/university/' + route + fragment, wait_until='domcontentloaded')
    expect(page.locator('#metrics')).to_be_visible()
    expect(page.locator('[data-school-profile]')).to_have_attribute('data-school-profile', qid)


def check_matrix(browser):
    reference = {}
    for width in (375, 320, 1440):
        page = start(browser, width)
        for lang in ('zh', 'en', 'ja'):
            for qid, query in ([(qid, False) for qid in schools[:2]] + [(qid, True) for qid in schools]):
                visit(page, qid, lang, query)
                if qid in schools[:2]:
                    expect(page.locator('.alumni-card')).to_have_count(16)
                    expect(page.locator('.school-contents')).to_be_visible()
                    expect(page.locator('.alumni-card:visible')).to_have_count(4 if width < 768 else 16)
                    expect(page.locator('#alumni [data-total]:visible')).to_contain_text('16')
                page.wait_for_timeout(200)
                bars = page.locator('#metrics dd').evaluate_all(
                    'es=>es.map(e=>[e.firstChild.textContent,parseFloat(e.querySelector("[style]").style.width)])')
                assert len(bars) == 5 and all(abs(float(n)-w) <= .0051 for n,w in bars)
                assert bars == reference.setdefault(qid, bars)
                assert page.locator('#metrics').inner_text().count('/ 100') >= 1
                assert page.locator('.school-rank strong').inner_text() == ['#1','#15','#858','#986'][schools.index(qid)]
                assert not page.locator('.school-social').count()
                sections = page.locator('section[data-school-section]').evaluate_all('els=>els.map(e=>e.id)')
                links = page.locator('#school-links a').evaluate_all('els=>els.map(e=>e.hash.slice(1))')
                assert links == (sections if len(sections) >= 4 else []), (lang,qid,sections,links)
                if qid == schools[3]:
                    assert not links
                if qid == schools[1]:
                    assert ('gaokao' in sections) == (lang == 'zh')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (lang,qid,width)
                results.append(dict(width=width, lang=lang, qid=qid, query=query, sections=sections, links=links))
        page.close()


def check_alumni(browser):
    page = start(browser, 320)
    visit(page, schools[0], query=False)
    cards = page.locator('.alumni-card:visible')
    more = page.locator('[data-more-people]')
    expect(cards).to_have_count(4)
    for width, count in [(375,4), (520,6), (700,8), (820,16), (320,4)]:
        page.set_viewport_size({'width':width, 'height':812})
        expect(cards).to_have_count(count)
        if width < 768:
            assert len(set(cards.evaluate_all('es=>es.map(e=>e.offsetTop)'))) == 2
        else:
            expect(more).to_be_hidden()
    cards.last.locator('a').focus()
    page.keyboard.press('Tab')
    expect(more).to_be_focused()
    more.tap()
    expect(cards).to_have_count(16)
    expect(cards.nth(4).locator('a')).to_be_focused()
    more.press('Enter')
    expect(cards).to_have_count(4)
    expect(more).to_be_in_viewport()
    expect(more).to_be_focused()
    file = next(root.glob('data/*/universities/Q13371/alumni.json'))
    payload = json.loads(file.read_text(encoding='utf8'))
    payload['people'] = payload['people'][:3]
    page.route('**/Q13371/alumni.json', lambda r:r.fulfill(json=payload))
    visit(page, schools[0])
    expect(cards).to_have_count(3)
    expect(more).to_be_hidden()
    payload['people'] = []
    visit(page, schools[0], query=False)
    expect(page.locator('#alumni')).to_be_hidden()
    expect(page.locator('a[href="#alumni"]')).to_have_count(0)
    page.close()


def check_gallery(browser):
    page = start(browser, 1024)
    visit(page, schools[0], query=False, fragment='#gallery')
    opener = page.locator('#gallery [aria-haspopup=dialog]')
    expect(opener).to_be_in_viewport()
    opener.press('Enter')
    dialog = page.locator('#gallery dialog[open]')
    strip = dialog.locator('.light-thumbnails')
    thumbs = strip.locator('button')
    expect(thumbs).to_have_count(16)
    thumbs.nth(3).click()
    expect(dialog.locator('[aria-live]')).to_have_text('4 / 16')
    page.keyboard.press('ArrowLeft')
    expect(thumbs.nth(2)).to_be_focused()
    page.set_viewport_size(dict(width=800,height=420))
    for _ in range(13):
        page.keyboard.press('ArrowRight')
    expect(thumbs.last).to_have_attribute('aria-current','true')
    expect(thumbs.last).to_be_in_viewport(ratio=.98)
    assert dialog.evaluate('e=>e.scrollHeight<=e.clientHeight+1 && e.scrollWidth<=e.clientWidth+1')
    dialog.locator('button').nth(1).click()
    expect(thumbs.first).to_be_in_viewport(ratio=.98)
    expect(dialog.locator('[aria-live]')).to_have_text('1 / 16')
    expect(dialog.locator('a')).to_have_attribute('href','/zh/image-credits/#Q13371')
    page.keyboard.press('Escape')
    expect(opener).to_be_focused()
    page.close()
    page = start(browser, 375)
    visit(page, schools[0])
    page.locator('#gallery [aria-haspopup=dialog]').tap()
    dialog = page.locator('#gallery dialog[open]')
    expect(dialog.locator('.light-thumbnails')).to_be_hidden()
    page.evaluate('''() => {
      window.modalEvents = [];
      document.addEventListener('click', e => modalEvents.push(e.target.closest('dialog') ? 'dialog' : 'background'), true);
      document.querySelector('dialog[open]').addEventListener('close', () => modalEvents.push('closed'));
    }''')
    box = dialog.locator('.light-photo').bounding_box()
    session = page.context.new_cdp_session(page)
    for kind, offset in [('touchStart',.8),('touchMove',.4),('touchEnd',0)]:
        points = [dict(x=box['x']+box['width']*offset,y=box['y']+box['height']/2)] if offset else []
        session.send('Input.dispatchTouchEvent', dict(type=kind, touchPoints=points))
    expect(dialog.locator('[aria-live]')).to_have_text('2 / 16')
    dialog.locator('button').nth(2).tap()
    expect(dialog).to_have_count(0)
    page.wait_for_timeout(450)  # Observe any delayed click after closing.
    assert page.evaluate('modalEvents') == ['closed']
    expect(page.locator('#gallery [aria-haspopup=dialog]')).to_be_focused()
    page.close()


def check_news(browser):
    page = start(browser, 375)
    pending = []
    page.route('**/api/v1/schools/*/news', lambda r: pending.append(r))
    def finish(n, qid=schools[0], status=200):
        items = [dict(title='Report '+str(i), url='https://example.org/'+str(i),
                      source='Campus', author='Author', language='en', sourceType='official',
                      summary='Summary '+str(i), publishedAt=f'2025-01-{20-i:02}T01:00:00Z') for i in range(n)]
        for _ in range(80):
            if pending:
                break
            page.wait_for_timeout(50)
        pending.pop(0).fulfill(status=status, headers={'Access-Control-Allow-Origin':'*'},
                               json=dict(schemaVersion=1, entityId=qid, updatedAt='2025-02-01T00:00:00Z', items=items))
        page.wait_for_timeout(300)
    visit(page, schools[0], 'en', fragment='#news')
    news = page.locator('#news')
    expect(news).to_have_count(0)
    finish(8)
    expect(news).to_be_in_viewport()
    expect(page.locator('#school-links a[href="#news"]')).to_have_count(1)
    expect(news.locator('[data-news-summary]')).to_have_text('Summary 0')
    expect(news.locator('time')).to_have_count(5)
    btn = news.locator('button')
    btn.tap()
    anchors = news.locator('a')
    expect(anchors).to_have_count(8)
    expect(anchors.nth(5)).to_be_focused()
    assert anchors.evaluate_all('els=>els.map(e=>e.href)') == ['https://example.org/'+str(i) for i in range(8)]
    btn.press('Space')
    expect(anchors).to_have_count(5)
    expect(btn).to_be_in_viewport()
    for n, status in [(5,200),(1,200),(0,200),(0,503)]:
        visit(page,schools[0],'en')
        finish(n,status=status)
        expect(anchors).to_have_count(n)
        expect(btn).to_have_count(0)
        expect(page.locator('#school-links a[href="#news"]')).to_have_count(int(n>0))
    visit(page,schools[0],'en')
    page.wait_for_timeout(150)
    page.evaluate("""()=>{history.pushState(null,'','?id=Q16952');dispatchEvent(new PopStateEvent('popstate'))}""")
    expect(page.locator('[data-school-profile]')).to_have_attribute('data-school-profile', schools[1])
    finish(8)
    finish(1,schools[1])
    expect(anchors).to_have_count(1)
    page.close()


def check_fallbacks(browser):
    page = start(browser, 320)
    file = next(root.glob('data/*/universities/Q581046.json'))
    record = json.loads(file.read_text(encoding='utf8'))
    university = record['university']
    university.pop('siteRank')
    university['metrics'] = {'financial':0,'faculty':None,'academic':.31}
    page.route('**/universities/Q581046.json', lambda r:r.fulfill(json=record))
    page.route('**/overviews/**', lambda r:r.fulfill(status=404,body=''))
    visit(page,schools[2])
    expect(page.locator('#metrics dd')).to_have_count(2)
    expect(page.locator('#metrics dd').last).to_contain_text('0.00')
    expect(page.locator('.school-rank')).to_have_count(0)
    expect(page.locator('#metrics p')).not_to_contain_text('911')
    record['profiles']['zh'].update(description='', infobox=[], externalRankings=[])
    page.goto(host+'/zh/university/?id=Q581046',wait_until='domcontentloaded')
    expect(page.locator('#metrics')).to_be_visible()
    expect(page.locator('#overview, .school-contents')).to_have_count(0)
    page.close()

    page = start(browser, 1440)
    payload = dict(schemaVersion=1,entityId=schools[0],updatedAt='2025-02-02T10:30:00Z',items=[])
    image = dict(path='/news/bennu.png',license='Public domain',credit='NASA',
                 source='https://commons.wikimedia.org/wiki/File:Bennu.png')
    for i in range(2):
        payload['items'].append(dict(title='Item '+str(i),publishedAt='2025-01-10T00:00:00Z',
                                    url='https://example.org/report/'+str(i),language='en',
                                    source='Journal',sourceType='media',image=image))
    page.route('**/api/v1/schools/*/news',lambda r:r.fulfill(json=payload,
               headers={'Access-Control-Allow-Origin':'*'}))
    visit(page,schools[0],'en')
    expect(page.locator('#news article img')).to_be_visible()
    expect(page.locator('#news [data-news-summary]')).to_have_count(0)
    page.route('**/news/bennu.png', lambda r:r.fulfill(status=404,body=''))
    visit(page,schools[0],'en',False)
    expect(page.locator('#news article')).to_contain_text('Item 0')
    expect(page.locator('#news img')).to_have_count(0)
    payload['items'][0].pop('image')
    page.unroute('**/news/bennu.png')
    visit(page,schools[0],'en')
    expect(page.locator('#news article')).to_contain_text('Item 0')
    expect(page.locator('#news img')).to_have_count(0)
    page.close()


def check_links(browser):
    for width in [320,1440]:
        page = start(browser,width)
        visit(page,schools[1],'zh',query=width==320)
        toc = page.locator('.school-contents')
        expect(toc).to_be_visible()
        if width == 320:
            toc.locator('button').tap()
        target = toc.locator('a[href="#metrics"]')
        target.focus()
        page.keyboard.press('Enter')
        expect(page.locator('#metrics')).to_be_focused()
        expect(page.locator('#metrics h2')).to_be_in_viewport()
        assert page.url.endswith('#metrics')
        page.go_back()
        page.wait_for_timeout(300)
        assert '#' not in page.url
        expect(toc).to_be_in_viewport()
        page.go_forward()
        expect(page.locator('#metrics h2')).to_be_in_viewport()
        if width == 320:
            toc.locator('button').tap()
            toc.locator('a[href="#overview"]').tap()
            expect(page.locator('#school-links')).to_be_hidden()
            expect(page.locator('#overview h2')).to_be_in_viewport()
        page.close()


with sync_playwright() as p:
    browser = p.chromium.launch(channel=args.channel)
    passed = []
    for check in (check_news, check_gallery, check_alumni, check_links, check_fallbacks, check_matrix):
        check(browser)
        assert not errors, errors
        passed.append(check.__name__)
        print(check.__name__, 'OK', len(results), flush=True)
    browser.close()
if args.report:
    args.report.write_text(json.dumps(dict(passed=passed, pages=results, errors=errors),indent=2),encoding='utf8')

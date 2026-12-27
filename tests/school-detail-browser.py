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
    # At 200% text size, reserve both playback labels without pushing the page
    # past the viewport or shifting the photo when the control is toggled.
    page = start(browser, 320)
    for query, width in ((False, 320), (True, 375)):
        page.set_viewport_size(dict(width=width, height=812))
        visit(page, schools[0], 'ja', query=query, fragment='#gallery')
        page.evaluate("document.documentElement.style.fontSize='32px'")
        gallery = page.locator('#gallery')
        toggle = gallery.get_by_role('button', name='スライドショーを再生', exact=True)
        expect(toggle).to_be_visible()
        page.evaluate('document.fonts.ready')
        def measure():
            return gallery.evaluate("""e => {
              const photo = e.querySelector('[aria-haspopup="dialog"]')
              const button = e.querySelector('button')
              return [document.documentElement.scrollWidth, e.scrollWidth, e.clientWidth,
                      photo.getBoundingClientRect().top - e.getBoundingClientRect().top,
                      button.scrollWidth - button.clientWidth]
            }""")
        before = measure()
        toggle.tap()
        pause = gallery.get_by_role('button', name='スライドショーを一時停止', exact=True)
        expect(pause).to_be_visible()
        after = measure()
        for total, content, available, _, extra in (before, after):
            assert total <= width and content <= available + 1 and extra <= 1, (before, after)
        assert abs(before[3] - after[3]) < 1, (before, after)
        pause.tap()
        expect(toggle).to_be_visible()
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


def check_identity(browser):
    page = start(browser, 375)
    for lang, label in [('zh', '学校官网'), ('en', 'University website'), ('ja', '大学公式サイト')]:
        for query in (False, True):
            visit(page, schools[0], lang, query)
            site = page.get_by_role('link', name=label, exact=True)
            expect(site).to_have_attribute('target', '_blank')
            expect(site.locator('svg[aria-hidden=true]')).to_have_count(2)
            site.focus()
            expect(site).to_be_focused()
            mark = page.locator('img.school-mark')
            expect(mark).to_have_attribute('alt', '')
            assert mark.evaluate("e=>e.width>110 && getComputedStyle(e).objectFit==='contain'")
            cover = page.locator('.school-cover')
            assert cover.evaluate('e=>e.offsetHeight < 394 && e.scrollHeight<=e.clientHeight+1')
        visit(page, schools[3], lang)
        initial = page.locator('.school-initial')
        expect(initial).to_have_text('W')
        expect(initial).to_have_attribute('aria-hidden','true')
        expect(page.locator('.school-cover > img')).to_have_count(0)
    visit(page, schools[0])
    page.set_viewport_size(dict(width=1440, height=900))
    expect(page.locator('.full-cover')).to_be_visible()
    assert page.locator('.full-cover').evaluate('e=>e.offsetHeight===470')
    page.route('**/logos/Q13371.*', lambda r:r.fulfill(body='broken',content_type='image/webp'))
    for query in (False, True):
        visit(page, schools[0], query=query)
        expect(page.locator('.school-initial')).to_have_text('哈')
        expect(page.locator('.has-campus')).to_be_visible()
    page.route('**/heros/Q13371.*', lambda r:r.abort())
    visit(page, schools[0], query=False)
    expect(page.locator('.school-initial')).to_have_text('哈')
    expect(page.locator('.has-campus')).to_have_count(0)
    assert page.locator('.school-cover').evaluate('e=>e.offsetHeight < 470')
    page.close()


def check_facts(browser):
    page = start(browser, 320)
    q = page.locator
    file = next(root.glob('data/catalog-*/universities/Q581046.json'))
    payload = json.loads(file.read_text(encoding='utf8'))
    profile = payload['profiles']['zh']
    fields = profile['infobox']
    page.route('**/overviews/**', lambda r:r.fulfill(status=404, body=''))
    page.route('**/data/*/universities/Q581046.json', lambda r:r.fulfill(json=payload))
    profile['infobox'] = fields[:8] + [dict(key='empty',label=' ',value=' ')]
    profile['description'] = '学校。'
    visit(page, schools[2])
    expect(q('#overview aside dt')).to_have_count(8)
    expect(q('#overview details')).to_have_count(0)
    profile['infobox'].insert(2, dict(key='address', label='CampusAddress' * 2, value='Street' * 30))
    visit(page, schools[2])
    rows = q('#overview aside dt:visible')
    expect(rows).to_have_count(8)
    summary = q('#overview summary')
    expect(summary).to_contain_text('1')
    summary.tap()
    expect(rows).to_have_count(9)
    assert len(set(rows.evaluate_all('els=>els.map(e=>e.offsetLeft)')))==1
    assert q('#overview aside').evaluate('e=>e.scrollWidth<=e.clientWidth')
    assert q('[data-profile-field=address] > *').evaluate_all(
        'cells=>cells.every(e=>e.scrollWidth<=e.clientWidth+1)')
    expect(q('[data-profile-field=address] dd')).to_have_text('Street' * 30)
    summary.press('Enter')
    expect(rows).to_have_count(8)
    expect(summary).to_be_focused()
    page.set_viewport_size(dict(width=1440, height=900))
    assert len(set(rows.evaluate_all('els=>els.map(e=>e.offsetLeft)')))==3
    profile['infobox'] = [dict(key='empty',label='Empty',value=' ')]
    visit(page, schools[2])
    expect(q('#overview aside')).to_have_count(0)
    visit(page, schools[0], query=False)
    assert q('#overview aside').bounding_box()['x'] > q('#school-introduction').bounding_box()['x']
    page.set_viewport_size(dict(width=320, height=812))
    data = json.loads(next(root.glob('school-profiles/v1/*/Q13371.json')).read_text(encoding='utf8'))
    url = 'https://example.org/' + 'department' * 15
    for entry in data['locales'].values():
        entry['infobox'] = [dict(key='website', label='Website', valueMd=url)]
    page.route('**/school-profiles/v1/*/Q13371.json', lambda r:r.fulfill(json=data))
    visit(page, schools[0])
    website = q('[data-profile-field=website] a')
    expect(website).to_have_text(url)
    expect(website).to_have_attribute('href', url)
    for size in (16, 24, 32):
        page.evaluate("n=>document.documentElement.style.fontSize=n+'px'", size)
        assert website.locator('..').evaluate('e=>e.clientWidth>100 && e.scrollWidth<=e.clientWidth+1')
        label = q('[data-profile-field=website] dt').bounding_box()
        value = website.locator('..').bounding_box()
        if size == 16:
            assert label['y'] == value['y']
        else:
            assert label['y'] + label['height'] <= value['y']
    page.close()


def check_loading(browser):
    # Hold the mandatory catalog response. Virtual time isolates the fast path from CPU speed.
    for lang, loading, retry in [('zh','正在加载大学资料…','重试'),
                                 ('en','Loading university details…','Retry'),
                                 ('ja','大学情報を読み込んでいます…','再試行')]:
        page = start(browser, 320)
        q = page.locator
        path = host + '/' + lang + '/university/?id='
        held = []
        pattern = '**/data/*/universities/Q581046.json'
        page.route(pattern, lambda r:held.append(r))
        page.clock.install()
        page.goto(path+schools[2], wait_until='domcontentloaded')
        expect(q('main [role=status]')).to_have_count(1)
        expect(q('.school-loading')).to_have_text(loading)
        expect(q('.school-loading span')).to_have_attribute('aria-hidden','true')
        held.pop().fulfill(status=503, body='')
        expect(q('main [role=alert]')).to_be_visible()
        expect(q('.school-loading')).to_have_count(0)
        page.get_by_role('button',name=retry,exact=True).press('Enter')
        expect(q('.school-loading')).to_have_text(loading)
        local(held.pop())
        expect(q('.school-cover')).to_be_visible()
        expect(q('.school-loading, main [role=alert]')).to_have_count(0)
        page.evaluate("""() => {
          window.flashes = 0;
          new MutationObserver(ms=>ms.forEach(m=>m.addedNodes.forEach(n=>{
            if(n.matches?.('.school-loading')) flashes++;
          }))).observe(document.body,{childList:true,subtree:true});
          window.moveToSchool = id=>{
            history.pushState(null,'','?id='+id);
            dispatchEvent(new PopStateEvent('popstate'));
          };
        }""")
        page.clock.pause_at(page.evaluate('new Date(Date.now()+1000).toISOString()'))
        page.evaluate("moveToSchool('Q4118834')")
        expect(q('[data-school-profile]')).to_have_attribute('data-school-profile',schools[3])
        page.evaluate("moveToSchool('Q581046')")
        expect(q('main [role=status]')).to_have_count(1)
        page.clock.fast_forward(250)
        assert not page.evaluate('flashes')
        local(held.pop())
        expect(q('[data-school-profile]')).to_have_attribute('data-school-profile',schools[2])
        page.clock.fast_forward(1000)
        assert not page.evaluate('flashes')
        page.evaluate("moveToSchool('bad')")
        expect(q('main [role=alert]')).to_be_visible()
        page.clock.fast_forward(600)
        assert not page.evaluate('flashes')
        expect(q('main button')).to_have_count(0)
        page.evaluate("moveToSchool('Q581046')")
        expect(q('main [role=status]')).to_have_count(1)
        page.clock.fast_forward(350)
        expect(q('.school-loading')).to_be_visible()
        page.evaluate("moveToSchool('Q4118834')")
        expect(q('[data-school-profile]')).to_have_attribute('data-school-profile',schools[3])
        local(held.pop())
        page.clock.fast_forward(500)
        expect(q('.school-initial')).to_have_text('W')
        expect(q('.school-loading')).to_have_count(0)
        page.evaluate("moveToSchool('Q581046')")
        expect(q('main [role=status]')).to_have_count(1)
        page.clock.fast_forward(400)
        expect(q('.school-loading')).to_be_visible()
        held.pop().fulfill(status=404,body='')
        expect(q('main [role=alert]')).to_be_visible()
        expect(q('.school-loading, main button')).to_have_count(0)
        page.close()

    # School-code queries resolve their title via the admissions directory.
    page = start(browser, 320)
    held = []
    page.route('**/data/admissions-schools.json', lambda r:held.append(r))
    page.goto(host + '/zh/university/?school=1457', wait_until='domcontentloaded')
    expect(page.locator('.school-loading')).to_be_visible()
    held.pop().fulfill(status=503, body='')
    expect(page.locator('.school-loading')).to_have_count(0)
    page.get_by_role('button', name='重试', exact=True).tap()
    expect(page.locator('.school-loading')).to_be_visible()
    local(held.pop())
    expect(page.locator('h1')).to_have_text('哈尔滨工业大学（威海）')
    expect(page.locator('.school-loading')).to_have_count(0)
    page.close()


with sync_playwright() as p:
    browser = p.chromium.launch(channel=args.channel)
    passed = []
    for check in (check_loading, check_identity, check_facts, check_news, check_gallery, check_alumni, check_links, check_fallbacks, check_matrix):
        check(browser)
        assert not errors, errors
        passed.append(check.__name__)
        print(check.__name__, 'OK', len(results), flush=True)
    browser.close()
if args.report:
    args.report.write_text(json.dumps(dict(passed=passed, pages=results, errors=errors),indent=2),encoding='utf8')

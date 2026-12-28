"""Playwright regression on a built site. All fixtures stay in intercepted responses."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit, unquote

from playwright.sync_api import expect, sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument('--dist', type=Path, default=Path('dist'))
parser.add_argument('--report', type=Path)
parser.add_argument('--channel')
args = parser.parse_args()
root = args.dist.resolve()
host = 'http://localhost:7115'
base = '/data/school-extras/v1/'
school = 'Q13371'
member = json.loads(next(root.glob('data/*/universities/Q13371/alumni.json')).read_text('utf8'))['people'][0]
report = dict(matrix=[], errors=[], checks=[])
titles = {
    'zh': '课程标题示例',
    'en': 'Illustrative course title',
    'ja': '講座名のサンプル',
}
bios = {
    'zh': '这是隔离测试中的人物简介示例。',
    'en': 'Sample introduction for the isolated test.',
    'ja': '動作確認用の人物紹介文です。',
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def packet(qid=school):
    urls = [
        ('icourse163', 'https://www.icourse163.org/course/DEMO-1234567890'),
        ('chinaooc', 'https://www.chinaooc.com.cn/course/' + 'a'*24),
        ('youtube', 'https://www.youtube.com/playlist?list=PL' + 'a'*32),
        ('edx', 'https://www.edx.org/learn/math/demo'),
        ('coursera', 'https://www.coursera.org/learn/demo-one'),
        ('coursera', 'https://www.coursera.org/learn/demo-two'),
    ]
    scope = dict(school_qid=qid, school_verified=True)
    courses = [dict(**scope, id='demo-'+str(i), platform=platform, url=url,
                    locales={lang:dict(reviewed=True, title=name+' '+str(i)) for lang,name in titles.items()})
               for i,(platform,url) in enumerate(urls,1)]
    people = [dict(**scope, person_qid=member['id'], name_en=member['names']['en'], identity_verified=True,
                   locales={lang:dict(reviewed=True,bio=bio) for lang,bio in bios.items()})] if qid == school else []
    return dict(schema_version=1,qid=qid,publication='approved',courses=courses,people=people)


class Fixture:
    def __init__(self, browser, width, motion='reduce', scale=1):
        self.page = browser.new_page(viewport=dict(width=width, height=812 if width<768 else 900),
                                     is_mobile=width<768, has_touch=width<768, reduced_motion=motion,
                                     device_scale_factor=scale, service_workers='block')
        self.page.on('pageerror', lambda e:report['errors'].append(str(e)))
        self.page.set_default_timeout(16000)
        self.page.route('**/*',self.route)
        self.files = {}
        self.requests = []
        self.held = []
        self.delay = False

    def publish(self, data, id=school):
        body = json.dumps(data,ensure_ascii=False).encode('utf8')
        version = sha(body)
        self.files['index.json'] = json.dumps(dict(schema_version=1,by_qid={id:version})).encode()
        self.name = id+'-'+version+'.json'
        self.files[self.name] = body

    def route(self,r):
        if not r.request.url.startswith(host+'/'):
            return r.abort()
        path = unquote(urlsplit(r.request.url).path)
        if path.startswith(base):
            name = path[len(base):]
            self.requests.append(name)
            if self.delay and name.startswith(school+'-'):
                self.held.append(r)
                return
            if name in self.files:
                return r.fulfill(body=self.files[name],content_type='image/webp' if name.endswith('.webp') else 'application/json')
        file = (root/path[1:]).resolve()
        if file.is_dir():
            file /= 'index.html'
        if not file.is_relative_to(root) or not file.is_file():
            return r.fulfill(status=404, body='')
        mime = {'.js':'text/javascript','.css':'text/css','.html':'text/html; charset=utf-8',
                '.json':'application/json','.webp':'image/webp'}
        r.fulfill(path=file,content_type=mime.get(file.suffix))

    def open(self, lang='zh', query=False, id=school, anchor=''):
        self.requests.clear()
        self.page.goto(host+'/'+lang+'/university/'+('?id='+id if query else id+'/')+anchor,
                       wait_until='domcontentloaded')
        expect(self.page.locator('#metrics')).to_be_visible()
        if id == school:
            expect(self.page.locator('.alumni-card')).to_have_count(16)


def check_layout(browser,lang,width,query):
    f = Fixture(browser,width)
    t = f.page
    q = t.locator
    data = packet()
    f.publish(data)
    f.open(lang,query,anchor='#courses')
    cards = q('#course-list a')
    expect(cards).to_have_count(6)
    expect(q('#courses')).to_be_focused()
    expect(q('#school-links a[href="#courses"]')).to_have_count(1)
    assert cards.evaluate_all('a=>a.map(n=>n.href)')==[c['url'] for c in data['courses']]
    assert q('.course-title').all_text_contents()==[c['locales'][lang]['title'] for c in data['courses']]
    assert cards.evaluate_all("a=>a.every(e=>e.target==='_blank' && e.rel.includes('noopener'))")
    assert f.requests==['index.json',f.name],f.requests
    assert t.evaluate('document.documentElement.scrollWidth === innerWidth')
    expect(cards.first).to_be_in_viewport(ratio=.98)
    right = q('.course-controls button').last
    left = q('.course-controls button').first
    if width<768:
        right.tap()
    else:
        right.press('Enter')
    expect(cards.nth(1)).to_be_in_viewport(ratio=.98)
    left.press('Space')
    expect(cards.first).to_be_in_viewport(ratio=.98)
    cards.first.press('End')
    expect(cards.last).to_be_focused()
    expect(cards.last).to_be_in_viewport(ratio=.98)
    cards.last.press('ArrowLeft')
    expect(cards.nth(4)).to_be_focused()
    cards.nth(4).press('Home')
    expect(cards.first).to_be_focused()
    expect(cards.first).to_be_in_viewport(ratio=.98)
    if width<768:
        box=q('#course-list').bounding_box()
        session=t.context.new_cdp_session(t)
        for event,x in [('touchStart',.85),('touchMove',.5),('touchMove',.1),('touchEnd',0)]:
            points=[dict(x=box['x']+box['width']*x,y=box['y']+50)] if x else []
            session.send('Input.dispatchTouchEvent',dict(type=event,touchPoints=points))
        t.wait_for_function("document.querySelector('#course-list').scrollLeft>50")
    toggle=q('[data-bio-toggle]')
    expect(toggle).to_have_count(1)
    name=q('.alumni-card a').first
    expect(name).to_have_attribute('href','https://www.wikidata.org/wiki/'+member['id'])
    name.focus()
    t.keyboard.press('Tab')
    expect(toggle).to_be_focused()
    if width<768:
        toggle.tap()
    else:
        toggle.press('Enter')
    expect(q('.alumni-bio p')).to_be_visible()
    expect(q('.alumni-bio p')).to_have_text(bios[lang])
    toggle.press('Space')
    expect(q('.alumni-bio p')).to_be_hidden()
    expect(toggle).to_be_focused()
    if width == 375:
        # Immediately alternate touch and keyboard, including autorepeat.
        for _ in range(3):
            toggle.tap()
            expect(q('.alumni-bio')).to_have_attribute('open', '')
            t.keyboard.down('Space')
            t.keyboard.down('Space')
            expect(q('.alumni-bio')).to_have_attribute('open', '')
            t.keyboard.up('Space')
            expect(q('.alumni-bio p')).to_be_hidden()
            expect(toggle).to_be_focused()
        # Moving focus away cancels pending activation, even when it returns.
        t.keyboard.down('Space')
        name.focus()
        toggle.focus()
        t.keyboard.up('Space')
        expect(q('.alumni-bio p')).to_be_hidden()
    assert q('.alumni-card:visible').count()==(4 if width<768 else 16)
    report['matrix'].append(dict(lang=lang,width=width,query=query,requests=len(f.requests)))
    t.close()


def check_updates(browser):
    f=Fixture(browser,320)
    t=f.page
    q=t.locator
    def empty():
        expect(q('.alumni-card')).to_have_count(16)
        t.wait_for_timeout(350)
        expect(q('#courses, [href="#courses"], [data-bio-toggle]')).to_have_count(0)
    f.open()
    empty()
    assert f.requests==['index.json']
    f.publish(packet())
    t.reload()
    expect(q('#course-list a')).to_have_count(6)
    expect(q('[data-bio-toggle]')).to_have_count(1)
    f.files.clear()
    t.reload()
    empty()
    for patch in [dict(qid='Q16952'),dict(publication='preview'),dict(courses=[],people=[])]:
        f.publish({**packet(),**patch})
        f.open(query=True)
        empty()
    f.files[f.name]=json.dumps(packet()).encode()
    f.open()
    empty()
    f.publish(packet())
    repeated=f.files[f.name].replace(b'"title":',b'"ti\\u0074le":"duplicate","title":',1)
    digest=sha(repeated)
    f.files[school+'-'+digest+'.json']=repeated
    f.files['index.json']=json.dumps(dict(schema_version=1,by_qid={school:digest})).encode()
    f.open()
    empty()
    f.publish(packet())
    f.files['index.json']=f.files['index.json'].replace(b'"Q13371":',b'"Q13371":"'+b'a'*64+b'","Q13371":')
    f.open()
    empty()
    assert f.requests==['index.json']
    f.files['index.json']=b'not JSON'
    f.open()
    empty()
    assert f.requests==['index.json']
    d=packet()
    d['courses'][0]['locales']['zh']['reviewed']=False
    d['courses'][1]['school_qid']='Q16952'
    d['courses'][2]['url']='#'
    d['courses'][3]['locales'].pop('zh')
    d['courses'][4]['cover']=dict(license='owned',approved=True,sha256='c'*64)
    d['courses'][4]['locales']['zh']['title']='测试课程'+('LongUnbrokenCourseTitle'*7)
    d['courses'][5]['cover']=dict(license='unknown',approved=False,sha256='d'*64)
    d['people'][0]['name_en']='Someone else'
    f.publish(d)
    f.open(query=True)
    expect(q('#course-list a')).to_have_count(2)
    q('#courses').scroll_into_view_if_needed()
    expect(q('.course-cover svg')).to_have_count(2)
    expect(q('.course-title').first).to_have_text(d['courses'][4]['locales']['zh']['title'])
    assert len([r for r in f.requests if 'covers/' in r])==1
    for font in [16,32]:
        t.evaluate('size=>document.documentElement.style.fontSize=size+"px"',font)
        assert q('#course-list li').first.evaluate("e=>e.clientWidth===e.parentElement.clientWidth && e.scrollWidth<=e.clientWidth+1")
    expect(q('[data-bio-toggle]')).to_have_count(0)
    d=packet()
    d['people'][0]['locales'].pop('ja')
    d['courses']=d['courses'][:1]
    f.publish(d)
    f.open('ja',True)
    expect(q('#course-list a')).to_have_count(1)
    expect(q('.course-controls, [data-bio-toggle]')).to_have_count(0)
    f.publish(packet())
    f.delay=True
    f.open(query=True)
    for _ in range(80):
        if f.held:
            break
        t.wait_for_timeout(50)
    assert len(f.held)==1
    t.evaluate("history.pushState(null,'','?id=Q16952');dispatchEvent(new PopStateEvent('popstate'))")
    expect(q('#overview')).to_have_attribute('data-school-profile','Q16952')
    f.held.pop().fulfill(body=f.files[f.name],content_type='application/json')
    empty()
    assert f.requests==['index.json',f.name]
    report['checks'].extend(['duplicate_index','duplicate_property','empty','refresh','withdrawal','wrong_school','pending','digest','bad_index',
                             'partial','failed_cover','unapproved_cover','zoom','missing_locale','late_response'])
    t.close()


def check_late_section(browser):
    for query in [False,True]:
        f=Fixture(browser,1024)
        f.delay=True
        f.publish(packet())
        f.open('zh',query,anchor='#gallery')
        t=f.page
        expect(t.locator('#gallery')).to_be_focused()
        opener=t.locator('#gallery [aria-haspopup]')
        opener.focus()
        expect(opener).to_be_focused()
        f.held.pop().fulfill(body=f.files[f.name],content_type='application/json')
        expect(t.locator('#school-links [href="#courses"]')).to_have_count(1)
        t.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r())))')
        expect(opener).to_be_focused()
        t.keyboard.press('Enter')
        expect(t.locator('#gallery dialog[open] .light-thumbnails button')).to_have_count(16)
        t.keyboard.press('Escape')
        expect(opener).to_be_focused()
        t.close()
    report['checks'].append('late_section_focus')


def main():
    with sync_playwright() as p:
        browser=p.chromium.launch(channel=args.channel)
        check_updates(browser)
        check_late_section(browser)
        for lang in ['zh','en','ja']:
            for width in [320,375,1440]:
                for query in [False,True]:
                    check_layout(browser,lang,width,query)
                print(lang,width,'OK',flush=True)
        browser.close()
    assert not report['errors'],report['errors']
    if args.report:
        args.report.write_text(json.dumps(report,indent=2),encoding='utf8')


if __name__=='__main__':
    main()

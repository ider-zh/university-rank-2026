"""Check the built school pages with offline responses. Fixtures never enter dist."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit
from playwright.sync_api import expect, sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument('--dist', type=Path, default=Path('dist'))
parser.add_argument('--channel')
parser.add_argument('--report', type=Path)
args = parser.parse_args()
root = args.dist.resolve()
host = 'http://localhost:8115'
prefix = '/data/school-stats/v1/'
school = 'Q13371'
report = dict(layouts=[], checks=[], errors=[])
long_label = 'HOMELAND SECURITY, LAW ENFORCEMENT, FIREFIGHTING AND RELATED PROTECTIVE SERVICES.'


def packet():
    rows = []
    def add(kind, year=2023, **fields):
        rows.append(dict(kind=kind, year=year, school_qid=school, reviewed=True, **fields))
    add('admission', value=45, n=12000)
    add('graduation_4', 2019, value=65)
    add('graduation_6', 2017, value=80)
    for kind,a,b in [('sat_total',1100,1400),('sat_erw',520,700),('sat_math',550,720),('act_composite',24,32)]:
        add(kind,p25=a,p75=b)
    def item(name, num, key='value'):
        zh,en,ja=name.split('/')
        return dict(label=dict(zh=zh,en=en,ja=ja),**{key:num})
    add('students', denominator=10000, items=[item(name,n) for name,n in [
        ('一年级/First year/1年生',40),('二年级/Second year/2年生',30),('三年级/Third year/3年生',20),
        ('四年级/Fourth year/4年生',10),('其他/Other/その他',0)]])
    add('majors',2022,denominator=460,items=[item(name,n,'count') for name,n in [
        ('传播与新闻/Communication and journalism/情報と報道',130),('建筑学/Architecture/建築学',100),
        ('自然资源/Natural resources/天然資源',90),('农业与相关科学/Agriculture/農学',50),
        ('其他/Other/その他',None)]])
    for kind,n in [('annual_cost',25000),('net_price',15000),('tuition_in',12500),('tuition_out',24000),
                   ('room_board',8500),('retention_ft4',80),('retention_pt4',69.5),('student_faculty',12)]:
        add(kind,value=n)
    return dict(qid=school,schema_version=1,publication='approved',school_verified=True,rows=rows)


class Fixture:
    def __init__(self,browser,w,scale=1):
        self.t = t = browser.new_page(viewport=dict(width=w,height=812 if w<768 else 960),
            device_scale_factor=scale,has_touch=w<768,is_mobile=w<768,reduced_motion='reduce',service_workers='block')
        self.files = {}
        self.requests = []
        self.hold = False
        self.pending = []
        self.us = None
        t.set_default_timeout(14000)
        t.on('pageerror',lambda e: report['errors'].append(str(e)))
        t.route('**/*',self.route)

    def publish(self,data):
        raw = data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        digest = hashlib.sha256(raw).hexdigest()
        self.name = school+'-'+digest+'.json'
        self.files = {'index.json':json.dumps(dict(schema_version=1,by_qid={school:digest})).encode(),self.name:raw}

    def route(self,r):
        if not r.request.url.startswith(host+'/'):
            return r.abort()
        path = unquote(urlsplit(r.request.url).path)
        if path.startswith(prefix):
            name = path[len(prefix):]
            self.requests.append(name)
            if self.hold and name.startswith(school+'-'):
                self.pending.append(r)
                return
            if name in self.files:
                return r.fulfill(body=self.files[name],content_type='application/json')
        if self.us is not None and path.startswith('/us-data/'):
            if self.us == 'error':
                return r.fulfill(status=503)
            return r.fulfill(json=self.us)
        file = (root/path[1:]).resolve()
        if file.is_dir():
            file /= 'index.html'
        if not file.is_relative_to(root) or not file.is_file():
            return r.fulfill(status=404,body='')
        mime = {'.js':'text/javascript','.css':'text/css','.html':'text/html; charset=utf-8',
                '.json':'application/json','.webp':'image/webp'}
        r.fulfill(path=file,content_type=mime.get(file.suffix))

    def open(self,lang='zh',query=True,qid=school,anchor=''):
        self.requests.clear()
        self.t.goto(host+'/'+lang+'/university/'+('?id='+qid if query else qid+'/')+anchor,wait_until='domcontentloaded')
        expect(self.t.locator('#metrics')).to_be_visible()


def measure(t):
    return t.evaluate("""()=>{const sections=[...document.querySelectorAll('.school-stats, #metrics, #us-data')];
    const all=sections.flatMap(e=>[e,...e.querySelectorAll('*')]);
    const errors=all.filter(e=>e.offsetWidth && e.clientWidth && e.scrollWidth>e.clientWidth+2 &&
      !['inline'].includes(getComputedStyle(e).display) && !e.matches('.sr-only,select,option'))
      .map(e=>[e.tagName,e.className,e.innerText?.slice(0,45),e.clientWidth,e.scrollWidth]);
    const cols=s=>getComputedStyle(document.querySelector(s)).gridTemplateColumns.split(' ').length;
    return {root:document.documentElement.scrollWidth,errors,metrics:cols('.metric-grid'),outcomes:cols('.outcome-grid')}}""")


def check_layout(browser, lang, width, query):
    f = Fixture(browser,width)
    t = f.t
    q = t.locator
    p = packet()
    if width==320:
        p['rows'][0]['value'] = 99.9999
        p['rows'][8]['items'][0]['label']['en'] = long_label
    f.publish(p)
    f.open(lang,query,anchor='#admissions')
    expect(q('#admissions')).to_be_focused()
    expect(q('.outcome-value')).to_have_count(4)
    assert f.requests==['index.json',f.name]
    assert q('#school-links a').evaluate_all('a=>a.map(e=>e.hash.slice(1))')==q('section[data-school-section]').evaluate_all('a=>a.map(e=>e.id)')
    assert q('.stat-ring').all_text_contents()==[str(p['rows'][0]['value'])+'%','65%','80%']
    expected=[(200,800,520,700),(200,800,550,720),(400,1600,1100,1400),(1,36,24,32)]
    expect(q('.stat-exam')).to_have_count(4)
    for n,(lo,hi,a,b) in enumerate(expected):
        exam=q('.stat-exam').nth(n)
        assert exam.locator('.stat-scale span').all_text_contents()==[str(lo),str(hi)]
        assert exam.locator('strong').inner_text()==f'{a} – {b}'
        x,w=exam.locator('i').evaluate('e=>[parseFloat(e.style.left),parseFloat(e.style.width)]')
        assert abs(x-(a-lo)*100/(hi-lo))<0.001 and abs(w-(b-a)*100/(hi-lo))<0.001
    assert q('#distributions i').count()==9
    assert q('#distributions i').nth(4).evaluate("e=>parseFloat(e.style.width)")==0
    assert abs(q('#distributions i').nth(5).evaluate("e=>parseFloat(e.style.width)")-13000/460)<0.001
    unreported={'zh':'未披露','ja':'非公表','en':'Not disclosed'}[lang]
    expect(q('#distributions')).to_contain_text(unreported)
    if width==320 and lang=='en':
        expect(q('#distributions')).to_contain_text(long_label)
    assert q('.stat-prices .stat-fact dd:first-of-type').all_text_contents()==['USD 25,000','USD 15,000']
    expect(q('#costs')).to_contain_text('12 ∶ 1')
    assert q('.outcome-value').all_text_contents()==['USD 99,572','USD 101,817','USD 14,000','70.7143%']
    assert '202' not in q('.outcome-grid').inner_text()
    expect(q('[data-campus-safety]')).not_to_have_attribute('open','')
    summaries = q('.outcome-defs summary')
    expect(summaries).to_have_count(4)
    for i in range(4):
        summaries.nth(i).press('Enter') if i % 2 else summaries.nth(i).click()
        expect(q('.outcome-defs[open]')).to_have_count(i + 1)
        expect(q('.outcome-defs p').nth(i)).to_be_visible()
    summaries.first.press('Space')
    expect(q('.outcome-defs[open]')).to_have_count(3)
    expect(q('.outcome-defs p').last).to_be_visible()
    summary=q('[data-campus-safety] summary')
    if width<768:
        summary.tap()
    else:
        summary.press('Space')
    filters=q('.report-filters select')
    expect(filters).to_have_count(4)
    cells=q('.campus-reports tbody td')
    expect(cells).to_have_count(11)
    assert cells.all_text_contents()[:4]==['0','0','16','6']
    assert q('.campus-reports th[scope=row]').count()==11
    filters.nth(3).select_option('Hate_Crimes')
    expect(q('.campus-reports table')).to_contain_text(unreported)
    filters.nth(0).select_option(index=1)
    assert filters.nth(0).input_value()!='1'
    filters.nth(0).select_option('1')
    filters.nth(1).select_option('2022')
    filters.nth(2).select_option('public')
    expect(q('.report-scope')).to_contain_text('2022')
    filters.nth(3).select_option('Fires')
    expect(filters.nth(2)).to_have_value('housing')
    filters.nth(3).select_option('Criminal_Offenses')
    text=q('#us-data').text_content()
    assert not any(s in text for s in ['UNITID','source file','Scorecard','MD_EARN','安全评分','Mapping version','涨幅','.csv','RPY_','起薪','映射版本'])
    for size in [16,32]:
        t.evaluate('n=>document.documentElement.style.fontSize=n+"px"',size)
        t.evaluate('document.fonts.ready')
        result=measure(t)
        report['layouts'].append(dict(lang=lang,query=query,width=width,size=size,**result))
        assert not result['errors'],(lang,width,size,result)
        if size==16:
            assert result['root']==width
        if size==32 and width==320:
            assert result['metrics']==result['outcomes']==1
    summary.press('Enter')
    expect(filters.first).to_be_hidden()
    t.close()


def check_live(browser):
    f=Fixture(browser,375)
    t=f.t
    q=t.locator
    for lang,word in [('en','Conflicting counts'),('zh','数值冲突'),('ja','報告数の不一致')]:
        f.open(lang,True,'Q190080')
        q('[data-campus-safety] summary').tap()
        q('.report-filters select').last.select_option('Fires')
        expect(q('tr').filter(has_text='Fifth Neville Apartments').locator('td')).to_have_text(word)
        assert f.requests==['index.json']
    f.open(qid='Q161562')
    expect(q('.outcome-value')).to_have_count(2)
    f.open(qid='Q1061104')
    expect(q('[data-campus-safety]')).to_have_count(1)
    expect(q('.outcome-value,.outcome-defs')).to_have_count(0)
    f.open(qid='Q4114428')
    t.wait_for_load_state('networkidle')
    assert not q('#us-data,.school-stats').count()
    f.open(qid='Q16952')
    t.wait_for_load_state('networkidle')
    assert not f.requests
    f.us='error'
    f.open()
    retry=t.get_by_role('button',name='重新加载学校统计')
    expect(retry).to_be_visible()
    data=json.loads(next(root.glob('us-data/*/'+school+'.json')).read_bytes())
    i=data['institutions'][0]
    i['outcomes']['median6'].update(reportingYear='2021–22')
    i['outcomes']['median10'].update(sourceFile=None,reportingYear='2023–24',observationYearKnown=True)
    i['outcomes']['repayment3'].update(status='suppressed')
    i['safety'][0]['metrics'][1].update(status='conflict')
    f.us=data
    retry.press('Enter')
    expect(q('.outcome-value')).to_have_count(3)
    expect(q('.outcome-grid')).to_contain_text('2023–24')
    expect(q('.outcome-grid')).not_to_contain_text('2021')
    q('[data-campus-safety] summary').tap()
    expect(q('.campus-reports tbody td').nth(1)).to_have_text('数值冲突')
    report['checks'].extend(['real_conflict_three_languages','sparse','safety_only','unmapped','outside_region','retry','known_year','mrc','metric_status'])
    t.close()


def check_updates(browser):
    f=Fixture(browser,320)
    t=f.t
    q=t.locator
    f.open(query=False)
    t.wait_for_load_state('networkidle')
    def empty():
        expect(q('.school-stats,#school-links a[href="#admissions"],#school-links a[href="#costs"],#school-links a[href="#distributions"]')).to_have_count(0)
    empty()
    assert f.requests==['index.json']
    p=packet()
    f.publish(p)
    t.reload()
    expect(q('.school-stats')).to_have_count(3)
    short=dict(kind='retention_pt_lt4',year=2022,value=52,school_qid=school,reviewed=True)
    f.publish({**p,'rows':[short]})
    t.reload()
    expect(q('#costs')).to_contain_text('不足四年制院校')
    assert not q('#costs p,#admissions,#distributions').count()
    f.files.clear()
    t.reload()
    t.wait_for_load_state('networkidle')
    empty()
    for error in ['school','duplicate','digest','pending','index']:
        f.publish(p)
        if error=='school':
            f.publish({**p,'qid':'Q16952'})
        if error=='pending':
            f.publish({**p,'publication':'pending'})
        if error=='duplicate':
            f.publish(f.files[f.name].replace(b'"kind":',b'"k\\u0069nd":"bad","kind":',1))
        if error=='index':
            f.files['index.json']=b'{"by_qid":{},"schema_version":1,"by_qid":{}}'
        if error=='digest':
            f.files[f.name]+=b' '
        f.open()
        t.wait_for_load_state('networkidle')
        empty()
        assert len(f.requests)==(1 if error=='index' else 2)
    f.publish(p)
    f.hold=True
    f.open()
    for _ in range(100):
        if f.pending: break
        t.wait_for_timeout(30)
    assert len(f.pending)==1
    def switch():
        t.evaluate("history.pushState(null,'','?id=Q190080');dispatchEvent(new PopStateEvent('popstate'))")
        expect(q('#overview')).to_have_attribute('data-school-profile','Q190080')
    switch()
    f.pending.pop().fulfill(body=f.files[f.name],content_type='application/json')
    t.wait_for_load_state('networkidle')
    empty()
    assert f.requests==['index.json',f.name]
    f.hold=False
    f.open()
    expect(q('.school-stats')).to_have_count(3)
    switch()
    empty()
    report['checks'].extend(['empty','reload','short_retention','withdrawal','school','duplicate','digest','pending','index','delayed_switch','loaded_switch'])
    t.close()


if __name__=='__main__':
    with sync_playwright() as p:
        b=p.chromium.launch(channel=args.channel)
        try:
            check_live(b)
            check_updates(b)
            for lang in ['zh','en','ja']:
                for width in (320,375,768,1440):
                    for query in [False,True]:
                        check_layout(b,lang,width,query)
                    print(lang,width,'OK',flush=True)
            assert not report['errors']
        finally:
            b.close()
            if args.report:
                args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')

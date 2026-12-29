import os
import json
import csv
import io
import unittest
from datetime import date
from pathlib import Path
from zipfile import ZipFile

from backend.ranking.lifecycle import decide,timeline

DAY=date(2026,12,26)


def time(s='+2020-01-01',precision=11):
    return dict(type='time',value=dict(time=s+'T00:00:00Z',precision=precision,
         before=0,after=0,timezone=0,calendarmodel='http://www.wikidata.org/entity/Q1985727'))


def qid(n):
    return {'type':'wikibase-entityid','value':{'id':'Q'+str(n),'entity-type':'item','numeric-id':n}}


def row(prop='P576',data=None,**kw):
    return dict(dict(q='Q1',prop=prop,data=data or time(),snak='value',rank='normal',qualifiers={}),**kw)


def qual(prop,value):
    return {prop:[dict(property=prop,snaktype='value',datavalue=value)]}


class Cases(unittest.TestCase):
    def result(self,*rs):
        return decide('Q1',rs,{},DAY)[0]

    def test_end(self):
        self.assertEqual(self.result(row(rank='preferred')),'exclude')
        self.assertEqual(self.result(row(),row('P1366',qid(2))),'exclude')

    def test_replacement(self):
        self.assertEqual(self.result(row('P1366',qid(2))),'exclude')
        self.assertEqual(self.result(row('P7888',qid(2))),'exclude')
        self.assertEqual(self.result(row('P1366',qid(1))),'review')

    def test_direction(self):
        self.assertEqual(self.result(*(row(k,qid(2)) for k in
            ('P1365','P361','P749','P1448','P3999','P31')),row('P1366',qid(1),q='Q2')),'allow')

    def test_bad_or_deprecated(self):
        self.assertEqual(self.result(row(rank='deprecated'),row(snak='novalue')),'allow')
        self.assertEqual(self.result(row(snak='somevalue')),'review')
        self.assertEqual(self.result(row('P1366',{'type':'junk'})),'review')
        self.assertEqual(self.result(row(data=time('+2026-02-29'))),'review')
        self.assertEqual(self.result(row(),row(snak='novalue')),'review')

    def test_future_merger(self):
        rows=[row(data=time('+2027-03-01')),row('P7888',qid(2))]
        self.assertEqual([r[:2] for r in timeline('Q1',rows,{},DAY)],
                         [['2026-12-26','future'],['2027-03-01','exclude']])
        self.assertEqual(self.result(row('P1366',qid(2),qualifiers=qual('P585',time('+2027-03-01')))),'future')
        self.assertEqual(decide('Q1',[rows[1]],{'Q2':[(date(2028,1,1),date(2028,1,1))]},DAY)[0],'future')

    def test_precision(self):
        self.assertEqual(self.result(row(data=time('+2026-00-00',9))),'review')
        self.assertEqual(self.result(row(data=time('+2026-12-00',10))),'review')
        self.assertEqual(self.result(row(data=time('+2026-11-00',10))),'exclude')
        self.assertEqual(self.result(row(data=time('+2026-12-26'))),'exclude')

    def test_scope(self):
        for k in ('P518','P582','P1480','P17'):
            self.assertEqual(self.result(row('P1366',qid(2),qualifiers=qual(k,time()))),'review')
        self.assertEqual(self.result(row('P1366',qid(2)),row('P1366',qid(3))),'review')
        self.assertEqual(self.result(row(),row(data=time('+2027-03-01'))),'review')

    @unittest.skipUnless(os.getenv('LIFECYCLE_ARCHIVE'), 'frozen lifecycle archive required')
    def test_frozen(self):
        root=Path(os.environ['LIFECYCLE_ARCHIVE'])
        plan=json.loads((root/'plan.json').read_bytes())
        choices={q:(status,reason) for q,t,status,reason in plan['rows'] if t==plan['base']}
        with ZipFile(root/'wiki-lifecycle-20261226.zip') as z:
            schools={r['qid']:r for r in csv.DictReader(io.StringIO(z.read('all.csv').decode('utf-8-sig')))}
        for status,ids in {
            'exclude':'Q1760244 Q15574 Q15576 Q14328110 Q7972044 Q25457133 Q100606019',
            'review':'Q587326 Q7347822 Q16496866 Q76009916',
            'future':'Q482703',
            'allow':'Q53122 Q123125135 Q1006251 Q3044628 Q15179385 Q49108'
        }.items():
            for q in ids.split():
                self.assertIn(q,schools)
                self.assertEqual(choices.get(q,('allow',''))[0],status,q)
        self.assertEqual(choices['Q100606019'][1],'P1366')
        self.assertEqual(schools['Q15576']['ranking_only'],'1')
        self.assertEqual(len(schools),41486)
        self.assertEqual(sum(int(v['baseline']) for v in schools.values()),2287)


if __name__=='__main__':
    unittest.main()

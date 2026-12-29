"""Original-subject lifecycle rules. No I/O or implicit clock."""
import calendar
import re
from datetime import date

ACTIVE = ('normal', 'preferred')
END = {'P576','P1366','P7888'}
DEFUNCT = {'Q11486291','Q55097243','Q15893266','Q129492653'}
SAFE = {'P1534','P828','P710','P1545','P1366','P1365','P7888','P1810','P790','P1706'}
TIME = {'P585','P580'}
ITEM = re.compile(r'Q[1-9][0-9]*')


def bounds(data):
    """Inclusive earliest/latest plausible day. Never round a year down to Jan 1."""
    if not isinstance(data,dict) or data.get('type')!='time':
        raise ValueError('invalid_time')
    v=data['value']
    match=re.fullmatch(r'\+([0-9]{4})-([0-9]{2})-([0-9]{2})T00:00:00Z',v['time'])
    if not match or v.get('calendarmodel')!='http://www.wikidata.org/entity/Q1985727':
        raise ValueError('calendar_or_time')
    if any(v.get(key)!=0 for key in ('timezone','before','after')):
        raise ValueError('uncertainty')
    y,m,d=map(int,match.groups())
    if not y or m>12 or d>31 or (not m and d):
        raise ValueError('invalid_time')
    if d:
        date(y,m,d)
    p=v['precision']
    if p==11:
        return date(y,m,d),date(y,m,d)
    if p==10:
        return date(y,m,1),date(y,m,calendar.monthrange(y,m)[1])
    if p==9:
        return date(y,1,1),date(y,12,31)
    raise ValueError('coarse')


def item(data):
    if not isinstance(data,dict) or data.get('type')!='wikibase-entityid':
        raise ValueError('invalid_item')
    v=data['value']
    q=v['id']
    if v['entity-type']!='item' or not ITEM.fullmatch(q) or v['numeric-id']!=int(q[1:]):
        raise ValueError('invalid_item')
    return q


def when(interval, day):
    lo,hi=interval
    return 'future' if day<lo else 'effective' if day>=hi else 'uncertain'


def intervals(qual):
    result=[]
    for k in sorted(TIME.intersection(qual)):
        if not qual[k]:
            raise ValueError('empty_time')
        for snak in qual[k]:
            if snak['snaktype']!='value' or snak['property']!=k:
                raise ValueError('missing_time')
            result.append(bounds(snak['datavalue']))
    return result


def decide(q,rows,births,day):
    issues=set()
    effective=set()
    future=set()
    undated=set()
    support=set()
    dates=[]
    targets=set()
    explicit_none=False
    for r in rows:
        k=r['prop']
        if r['q']!=q or r['rank'] not in ACTIVE or k not in END|{'P31','P582'}:
            continue
        if r['snak']=='novalue':
            explicit_none |= k=='P576'
            continue
        if r['snak']!='value':
            issues.add(k+'_unknown')
            continue
        qual=r['qualifiers']
        try:
            if k=='P31' and item(r['data']) not in DEFUNCT:
                continue
            if 'P518' in qual or 'P17' in qual:
                issues.add(k+'_limited_scope')
                continue
            if 'P582' in qual:
                # A validity endpoint on a claim does not close the subject.
                issues.add(k+'_bounded_claim')
                continue
            if set(qual)-SAFE-TIME:
                issues.add(k+'_qualifier_review')
                continue
            dates_here=intervals(qual)
            if k in ('P576','P582'):
                span=bounds(r['data'])
                dates_here.append(span)
                if k=='P576':
                    dates.append(span)
            elif k in ('P1366','P7888'):
                target=item(r['data'])
                if target==q:
                    issues.add('self_reference')
                    continue
                targets.add(target)
                # A future successor is not already in place. Its inception alone
                # cannot establish the actual date of transfer.
                starts=[span for span in births.get(target,[]) if span]
                if starts and not any(when(span,day)=='effective' for span in starts):
                    if dates_here and any(when(span,day)=='effective' for span in dates_here):
                        issues.add('successor_conflict')
                    elif any(when(span,day)=='uncertain' for span in starts):
                        issues.add('successor_time')
                    else:
                        future.add(k)
                    continue
            if dates_here and max(x[0] for x in dates_here)>min(x[1] for x in dates_here):
                issues.add(k+'_conflicting_dates')
                continue
            timing=when((max(x[0] for x in dates_here),min(x[1] for x in dates_here)),day) if dates_here else None
            if timing=='uncertain':
                issues.add(k+'_imprecise')
            elif timing=='future':
                future.add(k)
            elif k in ('P31','P582'):
                support.add(k)
            elif not dates_here:
                undated.add(k)
            else:
                effective.add(k)
        except (KeyError,ValueError,TypeError,OverflowError):
            issues.add(k+'_invalid_or_coarse')
    if len(targets)>1:
        issues.add('multiple_successors')
    if dates and max(x[0] for x in dates)>min(x[1] for x in dates):
        issues.add('conflicting_end')
    if dates and any(b and b[0]>min(x[1] for x in dates) for b in births.get(q,[])):
        issues.add('later_inception')
    if future and (effective or support):
        issues.add('future_conflict')
    if explicit_none and (effective or undated or support):
        issues.add('explicit_no_end')
    if issues:
        return 'review','|'.join(sorted(issues))
    if future:
        return 'future','|'.join(sorted(future))
    if effective or undated:
        return 'exclude','|'.join(sorted(effective|undated))
    if support:
        return 'review','|'.join(sorted(support))+'_check_subject'
    return 'allow',''


def timeline(q,rows,births,day):
    """Compile future changes once. Worker checks the local date on every claim."""
    points={day}
    def add(span):
        if span:
            points.update(d for d in span if d>day)
    for r in rows:
        if r['prop'] not in END|{'P582','P31'} or r['rank'] not in ACTIVE or r['snak']!='value':
            continue
        try:
            if r['prop'] in ('P1366','P7888'):
                for b in births.get(item(r['data']),[]):
                    add(b)
            elif r['prop'] in ('P576','P582'):
                add(bounds(r['data']))
            for span in intervals(r['qualifiers']):
                add(span)
        except (KeyError,ValueError,TypeError,OverflowError):
            continue
    result=[]
    for t in sorted(points):
        status,reason=decide(q,rows,births,t)
        if not result or result[-1][1:]!=[status,reason]:
            result.append([t.isoformat(),status,reason])
    return result

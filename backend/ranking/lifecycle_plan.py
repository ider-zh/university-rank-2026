"""Compile a reproducible lifecycle schedule from the exact r1 inputs and source projections."""
import argparse
import collections
import gzip
import hashlib
import json
from datetime import date
from pathlib import Path

from backend.ranking.lifecycle import ACTIVE, bounds, timeline, DEFUNCT

SOURCE = 'eaf268ca01235c7d566e60ce98aa422c69a5896588dfdf362bfef5212329a728'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def build(day, inputs, output):
    if not __debug__:
        raise RuntimeError("Run without -O for lineage checks")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    inp=inputs/'input.jsonl.gz'
    assert sha(inp)==SOURCE
    spec=read(inputs/'source.json')
    original=inputs/'master.json'
    assert sha(original)==spec['checks']['master.json']
    master=read(original)
    paths=[inputs/name for name in ('index.json','extra-v2.json','labels.json')]
    labels=read(paths[2])
    evidence=collections.defaultdict(list)
    births=collections.defaultdict(list)
    expected={}
    for p in paths[:2]:
        doc=read(p)
        assert all(spec['checks'][k]==v for k,v in doc['hashes'].items())
        for row in doc['records']:
            q,k=row['q'],row['prop']
            assert row['sid'].upper().startswith(q+'$')
            if k=='P571':
                if row['rank'] in ACTIVE and row['snak']=='value' and not row['qualifiers']:
                    try:
                        births[q].append(bounds(row['data']))
                    except (ValueError,TypeError,KeyError):
                        pass
                continue
            if k in ('P576','P1366','P31') and row['rank'] in ACTIVE and row['snak']=='value':
                assert row['sid'] not in expected
                expected[row['sid']]=row
            evidence[q].append(row)
    schools={}
    ends=set()
    replacements=set()
    with gzip.open(inp,'rt',encoding='utf8') as f:
        for line in f:
            a=json.loads(line)
            q=a['qid']
            assert q not in schools and (q in master)==(a['pool']=='main')
            keys=set()
            for src,r in a['claims']:
                prop=r['property_id']
                if src=='hits':
                    keys.add(prop)
                    continue
                if prop in ('P576','P1366') or (prop=='P31' and r['target_entity_id'] in DEFUNCT):
                    row=expected.pop(r['statement_id'])
                    assert (row['q'],row['prop'],row['data'])==(q,prop,r['value'])
                    assert src=='medical' or row['rank']==r['rank']
                    if prop=='P576':
                        ends.add(q)
                    if prop=='P1366':
                        replacements.add(q)
                if prop=='P571':
                    try:
                        span=bounds(r['value'])
                        if span not in births[q]:
                            births[q].append(span)
                    except (ValueError,TypeError,KeyError):
                        pass
            name=master[q]['name'] if q in master else labels.get(q,{}).get('label')
            if not name or name==q:
                name=a['links'].get('en') or next(iter(a['links'].values()),'')
            schools[q]=dict(pool=a['pool'],site=int(bool(a['links'])),name=name,
                            ranking_only=q in master and 'P31' not in keys)
    signals=ends|replacements
    assert not expected and not evidence.keys()-schools.keys()
    assert (len(ends),len(replacements),len(ends&replacements),len(signals),len(signals&master.keys()))==(2027,1018,758,2287,2206)
    assert len(schools)==41486 and len(master)==39790 and sum(s['ranking_only'] for s in schools.values())==1167
    assert hashlib.sha256('\n'.join(sorted(schools)).encode()).hexdigest()==spec['identifier_sha']
    plan=[]
    for q,s in schools.items():
        statuses=timeline(q,evidence.get(q,[]),births,day)
        s['baseline']=q in signals
        s['schedule']=statuses
        if statuses[0][1]!='allow' or len(statuses)>1:
            plan.extend([[q,*status] for status in statuses])
    data=dict(version='life133v1',base=day.isoformat(),input=SOURCE,ids=spec['identifier_sha'],
              sources={p.name:sha(p) for p in paths},rows=sorted(plan))
    (output/'plan.json').write_bytes(json.dumps(data,sort_keys=True,separators=(',',':')).encode())
    (output/'details.json').write_bytes(json.dumps(dict(schools=schools,evidence=evidence),ensure_ascii=False).encode())
    print(sha(output/'plan.json'))
    print(collections.Counter((s['schedule'][0][1],s['pool'],s['baseline']) for s in schools.values()))
    print(collections.Counter(s['schedule'][0][2] for s in schools.values()))
    print([(q,s['schedule']) for q,s in schools.items() if len(s['schedule'])>1])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--as-of',dest='day',type=date.fromisoformat,required=True)
    parser.add_argument('inputs',type=Path)
    parser.add_argument('output',type=Path)
    build(**vars(parser.parse_args()))

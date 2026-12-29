"""Compile one frozen graph input. No remote writes, no admission changes."""
from pathlib import Path
import csv,hashlib,json,gzip,re,collections,os
import argparse
import polars as pl
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_bytes())
def records(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def idx(rs):
    by={r['qid']:r for r in rs}
    assert len(by)==len(rs)
    return by
def build(D, G, R):
    if not __debug__:
        raise RuntimeError("Run without -O for lineage checks")
    R.mkdir(mode=0o700, parents=True, exist_ok=False)
    s=read(D/'source-projection.json')
    for p in [G/'master.json',G/'medical-review.csv',G/'ranking.json',G/'medical.parquet',G/'facts.parquet',G/'hits.parquet']:
        assert digest(p)==s['checks'][p.name],p
    m=read(G/'master.json')
    med=idx(records(G/'medical-review.csv'))
    routes=idx(records(D/'routing.csv'))
    previous=idx(records(D/'subjects.csv'))
    assert len(m)==39790 and len(med)==1696 and not set(m)&set(med)
    assert set(m)|set(med)==routes.keys() and len(routes)==41486
    assert all(q==r['id'] for q,r in m.items())
    live=read(D/'live.json')
    assert live['universities']==read(G/'ranking.json')['universities'] and len(live['universities'])==1000
    prior={x['id'] for x in live['universities']}
    assert prior-routes.keys()==set(s['external'])
    medical_links=collections.defaultdict(dict)
    for q,k,t in s.pop('medical_links'):
        assert q in med and k.endswith('wiki')
        lang=k[:-4].replace('_','-')
        assert lang not in medical_links[q]
        medical_links[q][lang]=t
    claims=collections.defaultdict(list)
    for fn in ['medical','facts','hits']:
        for row in pl.read_parquet(G/(fn+'.parquet')).iter_rows(named=True):
            q=row.pop('qid')
            assert q in (med if fn=='medical' else m)
            assert row['statement_id'].upper().startswith(q+'$')
            if 'datavalue_json' in row:row['value']=json.loads(row.pop('datavalue_json'))
            claims[q].append([fn,row])
    assert set(claims)==set(routes)
    counts=collections.Counter()
    with (R/'input.jsonl.gz').open('wb') as f, gzip.GzipFile(filename='',mode='wb',fileobj=f,mtime=0,compresslevel=4) as gz:
        for q in sorted(routes,key=lambda q:hashlib.sha256(q.encode()).digest()):
            a=m.get(q,{})
            pool='main' if a else 'medical'
            r=routes[q]
            assert (r['pool']=='main')==bool(a) and re.fullmatch(r'Q[1-9][0-9]*',q)
            links=a.get('links',medical_links.get(q,{}))
            counts[pool+('_english' if 'en' in links else '_local' if links else '_no_site')]+=1
            item=dict(qid=q,pool=pool,country=a.get('countryCode','ZZ'),links=links,prior=q in prior,
                      route=r['route'],risk=r['reasons'],independence=r['independence'],
                      eligibility='unchanged',history=previous.get(q),claims=claims[q])
            gz.write((json.dumps(item,ensure_ascii=False,separators=(',',':'))+'\n').encode())
    s.update(release=live['release'],live_sha=digest(D/'live.json'),counts=counts,input=digest(R/'input.jsonl.gz'),
        identifier_sha=hashlib.sha256('\n'.join(sorted(routes)).encode()).hexdigest(),history=len(previous))
    (R/'source.json').write_text(json.dumps(s,indent=2,sort_keys=True)+'\n')
    print(counts,s['input'],s['identifier_sha'])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("graph", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.inputs, args.graph, args.output)

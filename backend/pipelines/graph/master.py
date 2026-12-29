import csv, json, re
import duckdb as d
from pathlib import Path
def dump(name, data):
    with Path(name).open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=1)


def build():
    legacy={r['id'] for r in json.load(open('ranking.json'))['universities']}
    if len(legacy)!=1000: raise ValueError("Missing published universities")
    classes={x['qid']:x['institution_type'] for x in json.load(open('accepted_institution_classes.json'))}
    iso=dict(list(csv.reader(open('iso.csv')))[1:])
    m={}
    for q,t,k in d.sql("select qid,target_entity_id,property_id from 'hits.parquet' order by all").fetchall():
     r=m.setdefault(q,dict(id=q,types=[],ranking=[],countries=[],links={},flags=[],prior=q in legacy))
     if k=='P31':r['types'].append(classes[t])
     else:r['ranking'].append(k)
    for q,k,t in d.sql("select qid,property_id,target_entity_id from 'facts.parquet' where property_id in ('P17','P576','P1366','P749','P361') order by all").fetchall():
     if k=='P17':m[q]['countries'].append(t)
     else:m[q]['flags'].append(k)
    for q,k,v in d.sql("select * from 'sites.parquet' order by all").fetchall():
     m[q]['links'][k[:-4].replace('_','-')]=v
    names=dict(d.sql("select qid,first(text order by language!='en',language) from 'names.parquet' group by qid").fetchall())
    for q,r in m.items():
     for k in ('types','ranking','countries','flags'):r[k]=sorted(set(r[k]))
     r['countryCode']=iso.get(r['countries'][0],'ZZ') if len(r['countries'])==1 else 'ZZ'
     if not re.fullmatch('[A-Z]{2}',r['countryCode'] or ''):r['countryCode']='ZZ'
     r['name']=names.get(q,q)
     r['stratum']='english' if 'en' in r['links'] else 'local' if r['links'] else 'structured'
     r['specialist']='specialist_institution' in r['types']
    if len(m)!=39790: raise ValueError("Candidate set drift")
    dump('master.json',m)
    dump('prior-only.json',sorted(legacy-set(m)))


if __name__ == "__main__":
    build()

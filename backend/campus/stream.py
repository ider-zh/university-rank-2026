"""Incremental campus publisher. Runs under the campus account on 227."""
import collections, fcntl, hashlib, json, os, re, sys, time, unicodedata
from pathlib import Path
from PIL import Image
from backend.campus import db
from psycopg.types.json import Jsonb as J

home = Path.home()
root = home/'.local/share/unirank-campus/discovery-20261221-blind'
stage = root/'stage'
sign = home/'.local/share/unirank-campus-sign'
out = root/'stream'
catalog = sign/'catalogs'
sys.path.insert(0,str(sign))
import upload

hold = set("Q49117 Q201492 Q604470 Q2738646 Q162684 Q772421 Q1859178 Q83259 Q143451 Q1574185".split())
def read(p):
    return json.loads(p.read_bytes())
def write(p,x):
    b = json.dumps(x,ensure_ascii=False).encode()
    if p.exists() and p.read_bytes()==b: return
    tmp = p.with_suffix('.tmp')
    tmp.write_bytes(b)
    tmp.replace(p)
def norm(s):
    return ' '.join(re.findall(r'[^\W_]+',unicodedata.normalize('NFKC',s).casefold()))
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def check(a,names):
    q,h = a['qid'],a['hash']
    if q in hold or q not in names: return 'school'
    if not all(re.fullmatch('[a-f0-9]{64}',v) for v in [h,a['rawHash'],a['vision']]): return 'hash'
    if not a['source'].startswith('https://commons.wikimedia.org/wiki/File:') or not a['original'].startswith('https://upload.wikimedia.org/') or not a['author'].strip() or '<' in a['author']: return 'credit'
    lic = a['license'].lower()
    if lic=='cc0': path='publicdomain/zero/1.0'
    elif re.fullmatch(r'cc by(-sa)? (2\.0|2\.5|3\.0|4\.0)',lic): path='licenses/'+lic[3:].replace(' ','/')
    else: return 'license'
    if not re.fullmatch('https?://creativecommons[.]org/'+re.escape(path)+r'(/deed[.][a-z-]+|/)?',a['licenseUrl']): return 'license'
    label = norm(names[q]['en'])
    if len(label)<8 or not any(' '+label+' ' in ' '+norm(v)+' ' for v in (a['title'],a['method'])): return 'school'
    v=read(stage/'vision'/f"{q}-{a['vision']}.json")
    if v['qid']!=q or v['sha256']!=a['vision']: return 'vision'
    cap = v['result']
    if cap.get('image') is not True or not all(cap.get(k) for k in ['zh','en','ja']): return 'vision'
    s=(a['title']+' '+cap['en']).lower()
    if re.search(r'\b(icpc|competition|award|contest|conference|gathering|lecturer|speaking|seated|participants|festival|racing|athletes|portrait|poster|group|men|women|man|woman|crowd|speaker|lectern|speech|event|festival|ceremony|protest|strike|meeting|conference|demolition|hospital|patient|marching|rally|concert|police|protesters|match|players|football|advertisement|logo|map|drawing|painting|illustration|diagram|graduation|audience|microphone|selfie|headshot|parade|march|posing|podium|performance|crosses|statue|sculpture|military)\b',s): return 'subject'
    if not re.search(r'\b(buildings?|library|campus|facade|hall|courtyard|architecture|tower|entrance|classroom|laboratory|garden|quadrangle|walkway|exterior|interior)\b',cap['en'].lower()): return 'subject'
    a['caption']={k:cap[k] for k in ('zh','en','ja')}
    return 'ok'

def project(conn):
    rows=conn.execute("""select qid,sha256,width,height,caption,title,commons_page,author,license,license_url,score,evidence->>'rawHash'
      from campus.photos where run_id like 'stream-%' and publish_status='published' and rights_status='licensed' order by photo_id""").fetchall()
    by=collections.defaultdict(list)
    for q,h,w,ht,c,t,s,au,l,u,score,raw in rows:
        by[q].append(dict(hash=h,width=w,height=ht,caption=[c[k] for k in ['zh','en','ja']],credits=[dict(title=t,source=s,author=au,license=l,licenseUrl=u)],score=score))
    for q,photos in by.items():
        write(out/'public'/(q+'.json'),dict(id=q,release=release,photos=photos))
    for p in (out/'public').glob('Q*.json'):
        if p.stem not in by: p.unlink()
    return len(rows),len(by)

def save(conn,a,w,ht,size,key):
    q,h=a['qid'],a['hash']
    run='stream-'+a['run']
    with conn.transaction():
        conn.execute("""insert into campus.collection_runs(run_id,trigger_kind,scope,status,started_at,finished_at)
        values (%s,'backfill','qids','succeeded',now(),now()) on conflict(run_id) do nothing""",(run,))
        album=conn.execute("""insert into campus.albums(qid,names,school_name,publish_status,rights_status,latest_run_id,generated_at)
        values (%s,%s,%s,'published','licensed',%s,now()) on conflict(qid) do update set
        publish_status='published',latest_run_id=excluded.latest_run_id,generated_at=now() returning album_id""",(q,J(names[q]),names[q]['en'],run)).fetchone()[0]
        pid=conn.execute("""insert into campus.photos(album_id,qid,sha256,original_format,processed_format,width,height,bytes,
        storage_backend,storage_key,cdn_url,caption,score,rights_status,publish_status,title,commons_page,source_url,author,license,license_url,run_id,evidence)
        values (%s,%s,%s,'jpeg','webp',%s,%s,%s,'seaweed',%s,%s,%s,%s,'licensed','published',%s,%s,%s,%s,%s,%s,%s,%s) returning photo_id""",
        (album,q,h,w,ht,size,key,upload.DEFAULT_CDN+'/unirank-campus/'+key,J(a['caption']),J(a['scores']),a['title'],a['source'],a['original'],a['author'],a['license'],a['licenseUrl'],run,J({k:a[k] for k in ('rawHash','vision','method','run','transformation')}))).fetchone()[0]
        conn.execute("""insert into campus.sources(photo_id,provider,source_url,commons_page,author,license,license_url,original_url,metadata,note)
        values (%s,'commons-wikimedia',%s,%s,%s,%s,%s,%s,%s,%s)""",(pid,a['source'],a['source'],a['author'],a['license'],a['licenseUrl'],a['original'],J({'rawHash':a['rawHash']}),a['transformation']))

def run(limit):
    apply=limit>0
    stats=collections.Counter()
    base=read(stage/'baseline.json')
    seen={x['hash'] for x in base}
    sources={x['source'] for x in base}
    with db.connect('rw' if apply else 'ro') as conn:
        conn.autocommit=True
        prior=conn.execute("select sha256,commons_page,evidence->>'rawHash',run_id from campus.photos").fetchall()
        seen.update(x[0] for x in prior)
        sources.update(x[1] for x in prior)
        raw={x[2] for x in prior}
        published={x[0] for x in prior if (x[3] or '').startswith('stream-')}
        queue=[]
        retry_path=out/'retry.json'
        retry=read(retry_path) if apply and retry_path.exists() else {}
        retry={k:v for k,v in retry.items() if k not in published}
        files=sorted((stage/'accepted').glob('Q*/*.json'),key=lambda p:p.stat().st_mtime,reverse=True)
        for p in files:
            try:
                a=read(p)
                q,h=a['qid'],a['hash']
                if h in published: continue
                if h!=p.stem or q!=p.parent.name or not re.fullmatch(r'(cycle|fill10)-[a-zA-Z0-9-]+',a['run']): raise ValueError()
                if h in seen or a['source'] in sources or a['rawHash'] in raw: stats['duplicate']+=1; continue
                reason=check(a,names)
                if reason!='ok': stats[reason]+=1; continue
                if retry.get(h,0)>time.time():
                    stats['waiting']+=1
                    continue
                if len(queue)>=limit and apply: stats['waiting']+=1;continue
                asset=stage/'webp'/q/(h+'.webp')
                if digest(asset)!=h or digest(stage/'raw'/q/(a['rawHash']+'.jpg'))!=a['rawHash']:raise ValueError()
                with Image.open(asset) as im:
                    if im.format!='WEBP': raise ValueError()
                    im.load()
                    queue.append((a,asset,im.width,im.height))
                seen.add(h); raw.add(a['rawHash']);sources.add(a['source'])
            except Exception: stats['invalid']+=1
        print(stats,len(queue),[a['title'] for a,*_ in queue[:4]],flush=True)
        if not apply:return
        count,schools=project(conn)
        def update():
            write(retry_path,retry)
            write(out/'stats.json',dict(stats,retrying=len(retry),checked=int(time.time()),total=len(files),published=count,schools=schools,pending=len(queue)-stats['added']+stats['waiting']))
        update()
        if not queue:return
        reg=read(catalog/'registry.json')
        for a,*_ in queue:
            q=a['qid']
            file=catalog/reg.setdefault(q,{'catalog':q+'.json','name':names[q]['en']})['catalog']
            items=read(file) if file.exists() else []
            if not any(i['hash']==a['hash'] for i in items):
                items.append(dict(hash=a['hash'],reviewed=True,license=a['license'],licenseValid=True,source=a['source']))
                write(file,items)
        write(catalog/'registry.json',reg)
        time.sleep(11)
        token=(home/'.config/unirank-campus/sign-token').read_text().strip()
        for a,asset,w,ht in queue:
            try:
                result=upload.upload_photo(qid=a['qid'],entry=dict(a,reviewed=True),asset=asset,signer=upload.DEFAULT_SIGNER,token=token,cdn_base=upload.DEFAULT_CDN)
                if result.get('cdnSha256')!=a['hash'] or result['key']!=a['qid']+'/'+asset.name: raise RuntimeError(result['status'])
                save(conn,a,w,ht,asset.stat().st_size,result['key'])
                count,schools=project(conn)
                retry.pop(a['hash'],None)
                stats['added']+=1
            except Exception as ex:
                print(a['qid'],type(ex).__name__,str(ex).splitlines()[0][:100] if isinstance(ex,db.psycopg.Error) else 'verification failed',flush=True)
                retry[a['hash']]=time.time()+900
                stats['errors']+=1
            update()
            if stats['errors']>=3: break
        if stats['errors']:sys.exit(1)

if __name__=='__main__':
    coverage=read(stage/'coverage.json')
    release=coverage['release']
    ranking=root/'release/public/data'/release/'ranking.json'
    if digest(ranking)!=coverage['ranking_sha256']: raise RuntimeError('ranking drift')
    names={a['id']:a['names'] for a in read(ranking)['universities']}
    limit=int(sys.argv[1]) if len(sys.argv)>1 else 0
    if limit:
        (out/'public').mkdir(parents=True,exist_ok=True)
        lock=(out/'lock').open('a')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    run(limit)

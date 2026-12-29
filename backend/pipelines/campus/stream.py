"""Incremental campus publisher."""
import collections, hashlib, json, os, re, sys, time, unicodedata
from contextlib import contextmanager
from pathlib import Path
from PIL import Image
from . import config, db
from .visibility import DISPLAY, HOLD, authorized_grants, current_credits, display_change, load_exclusions
from . import future_cycle, review_gate
from psycopg.types.json import Jsonb as J

root = config.WORK_DIR
stage = root/'stage'
out = root/'stream'
catalog = Path(os.environ.get("CAMPUS_SIGN_CATALOG", root/"catalogs"))

hold = HOLD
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

# Short names in titles are ambiguous. Only a reviewed image with unchanged
# intake evidence can use a Commons category in place of the full school name.
reviews = read(config.POLICY_DIR/'stream_reviews.json')
excluded = load_exclusions()

def matches_review(a, label, review):
    record = json.dumps(a, sort_keys=True, ensure_ascii=False).encode()
    if hashlib.sha256(record).hexdigest() != review['recordSha256']:
        return False
    if a['pageid'] != review['pageid'] or not re.fullmatch('[0-9a-f]{64}', a['metadataKey']):
        return False
    if norm(review['category']) not in ('campus of the '+label, 'events at the '+label):
        return False
    page = read(stage/'http'/a['metadataKey'])['query']['pages'][str(a['pageid'])]
    info = page['imageinfo'][0]
    meta = info['extmetadata']
    return (page['title'] == a['title'] and info['descriptionurl'] == a['source']
            and info['sha1'] == a['sha1'] and info['url'] == a['original']
            and review['category'] in meta['Categories']['value'].split('|')
            and meta['LicenseShortName']['value'] == a['license']
            and meta['LicenseUrl']['value'] == a['licenseUrl']
            and a['credit'].strip() and '<' not in a['credit']
            and all(review['caption'].get(k, '').strip() for k in ('zh','en','ja')))

def individual_grants(only=None):
    return authorized_grants(out, release, only=only)


def check(a,names,proof=None,schools=None):
    q,h = a['qid'],a['hash']
    if (q,h) in excluded: return 'excluded'
    if q not in names: return 'school'
    restricted = review_gate.REPLACEMENTS.get(q+'/'+h)
    if restricted and (not proof or review_gate.digest(proof) != restricted['proof']):
        return 'evidence'
    if q in hold or review_gate.special_batch(q+'/'+h):
        if proof is None or not review_gate.individually_reviewed(q+'/'+h, proof, individual_grants(q+'/'+h)):
            return 'school'
    if h in review_gate.BLOCKS.get(q, {}): return 'blocked'
    if not all(re.fullmatch('[a-f0-9]{64}',v) for v in [h,a['rawHash'],a['vision']]): return 'hash'
    if proof is not None:
        if review_gate.digest(a) != proof['recordSha256']: return 'evidence'
        if not re.fullmatch('[0-9a-f]{64}', a['metadataKey']): return 'hash'
        page = read(stage/'http'/a['metadataKey'])['query']['pages'][str(a['pageid'])]
        v = read(stage/'vision'/f"{q}-{a['vision']}.json")
        if v['qid'] != q or v['sha256'] != a['vision']: return 'vision'
        extra = proof.get('supplement')
        result = review_gate.verify(a, page, v['result'], schools, proof['caption'], extra)
        if result != proof: return 'evidence'
        a['artist'] = a['author']
        a['author'] = review_gate.reviewed_credit(a, page, extra)
        a['reviewSha256'] = review_gate.digest(proof)
        a['caption'] = proof['caption']
        return 'ok'
    if not a['source'].startswith('https://commons.wikimedia.org/wiki/File:') or not a['original'].startswith('https://upload.wikimedia.org/') or not a['author'].strip() or '<' in a['author']: return 'credit'
    lic = a['license'].lower()
    if lic=='cc0': path='publicdomain/zero/1.0'
    elif re.fullmatch(r'cc by(-sa)? (2\.0|2\.5|3\.0|4\.0)',lic): path='licenses/'+lic[3:].replace(' ','/')
    else: return 'license'
    if not re.fullmatch('https?://creativecommons[.]org/'+re.escape(path)+r'(/deed[.][a-z-]+|/)?',a['licenseUrl']): return 'license'
    label = norm(names[q]['en'])
    if len(label)<8: return 'school'
    review = reviews.get(q, {}).get(h)
    if review:
        if not matches_review(a, label, review): return 'school'
    elif not any(' '+label+' ' in ' '+norm(v)+' ' for v in (a['title'],a['method'])): return 'school'
    v=read(stage/'vision'/f"{q}-{a['vision']}.json")
    if v['qid']!=q or v['sha256']!=a['vision']: return 'vision'
    cap = v['result']
    if cap.get('image') is not True or not all(cap.get(k) for k in ['zh','en','ja']): return 'vision'
    caption = review['caption'] if review else cap
    s=' '.join((a['title'],cap['en'],caption['en'])).lower()
    if re.search(r'\b(icpc|competition|award|contest|conference|gathering|lecturer|speaking|seated|participants|festival|racing|athletes|portrait|poster|group|men|women|man|woman|crowd|speaker|lectern|speech|event|festival|ceremony|protest|strike|meeting|conference|demolition|hospital|patient|marching|rally|concert|police|protesters|match|players|football|advertisement|logo|map|drawing|painting|illustration|diagram|graduation|audience|microphone|selfie|headshot|parade|march|posing|podium|performance|crosses|statue|sculpture|military)\b',s): return 'subject'
    if not re.search(r'\b(buildings?|library|campus|facade|hall|courtyard|architecture|tower|entrance|classroom|laboratory|garden|quadrangle|walkway|exterior|interior)\b',caption['en'].lower()): return 'subject'
    if review: a['author'] = a['credit']
    a['caption']={k:caption[k] for k in ('zh','en','ja')}
    return 'ok'

def apply_credit(q, photo, decision):
    h = photo['hash']
    if (decision['id'] != q+'/'+h or decision['public'] != review_gate.digest(photo)
            or photo['credits'][0]['author'] != decision['prior']):
        raise ValueError('credit projection drift')
    a = read(stage/'accepted'/q/(h+'.json'))
    if (a['qid'] != q or a['hash'] != h or review_gate.digest(a) != decision['record']
            or not re.fullmatch('[0-9a-f]{64}', a['metadataKey'])):
        raise ValueError('credit intake drift')
    page = read(stage/'http'/a['metadataKey'])['query']['pages'][str(a['pageid'])]
    meta = page['imageinfo'][0]['extmetadata']
    if (review_gate.digest(page) != decision['page'] or a['credit'] != decision['designated']
            or any(hashlib.sha256(meta.get(k, {}).get('value', '').encode()).hexdigest() != value
                   for k, value in decision['fieldSha256'].items())
            or review_gate.plain(meta['Attribution']['value']) != a['credit']):
        raise ValueError('credit metadata drift')
    photo['credits'][0]['author'] = review_gate.credit(a, decision['designated'])


def current_grant(q, h, grants):
    proof = grants.get(q+'/'+h)
    if not review_gate.individually_reviewed(q+'/'+h, proof, grants):
        return None
    try:
        a = read(stage/'accepted'/q/(h+'.json'))
        if (check(a,names,proof,review_gate.Schools(names)) == 'ok'
                and digest(stage/'raw'/q/(a['rawHash']+'.jpg')) == a['rawHash']
                and digest(stage/'webp'/q/(h+'.webp')) == h):
            return a
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        pass
    return None


def withdraw(conn):
    """Remove only invalidated entries before reading any new selection or retry state."""
    inventory={(q,h):(ok,proof) for q,h,ok,proof in conn.execute("""select qid,sha256,
        publish_status='published' and rights_status='licensed',evidence->>'reviewSha256' from campus.photos
        where run_id like 'stream-%'""").fetchall()}
    if not any(ok for ok,_ in inventory.values()):
        raise ValueError('empty stream database')
    grants=individual_grants()
    albums=[]
    for path in (out/'public').glob('Q*.json'):
        album=read(path)
        q=path.stem
        if album.get('id') != q or album.get('release') != release:
            raise ValueError('projection release drift')
        if any((q,p['hash']) not in inventory for p in album['photos']):
            raise ValueError('incomplete stream database')
        albums.append((path,q,album))
    for path,q,album in albums:
        kept=[]
        for photo in album['photos']:
            h=photo['hash']
            if not inventory[q,h][0] or (q,h) in excluded:
                continue
            if q in hold or review_gate.special_batch(q+'/'+h):
                a = current_grant(q,h,grants)
                if not a or inventory[q,h][1] != a['reviewSha256']:
                    continue
            if q+'/'+h in DISPLAY:
                record = conn.execute("""select author,caption from campus.photos
                    where qid=%s and sha256=%s and run_id like 'stream-%%'""", (q,h)).fetchone()
                if not record:
                    continue
                prior = dict(photo, credits=[dict(photo['credits'][0], author=record[0])],
                             caption=[record[1][lang] for lang in ('zh','en','ja')])
                photo = display_change(out,q,prior)
                if not photo:
                    continue
            kept.append(photo)
        if kept != album['photos']:
            if kept: write(path,dict(album,photos=kept))
            else: path.unlink()


def expected_albums(conn):
    """Compute the complete visible set from the DB and checked private policy."""
    rows=conn.execute("""select qid,sha256,width,height,caption,title,commons_page,author,license,license_url,score,evidence->>'rawHash',evidence->>'reviewSha256'
      from campus.photos where run_id like 'stream-%' and publish_status='published' and rights_status='licensed' order by photo_id""").fetchall()
    by=collections.defaultdict(list)
    corrections = None
    grants = individual_grants()
    for q,h,w,ht,c,t,s,au,l,u,score,raw,proof_hash in rows:
        if (q,h) in excluded: continue
        if q in hold or review_gate.special_batch(q+'/'+h):
            a = current_grant(q,h,grants)
            if (not a or a['reviewSha256'] != proof_hash or a['caption'] != c
                    or (a['author'],a['title'],a['source'],a['license'],a['licenseUrl'],a['rawHash'])
                    != (au,t,s,l,u,raw)):
                continue
        original = dict(hash=h,width=w,height=ht,caption=[c[k] for k in ['zh','en','ja']],credits=[dict(title=t,source=s,author=au,license=l,licenseUrl=u)],score=score)
        photo = display_change(out, q, original)
        if not photo: continue
        by[q].append(photo)
        if corrections is None: corrections = current_credits(out)
        decision = corrections.get(q+'/'+h)
        if decision:
            apply_credit(q, by[q][-1], decision)
    return {q:dict(id=q,release=release,photos=photos) for q,photos in by.items()}


def project(conn):
    by = expected_albums(conn)
    for q,album in by.items():
        write(out/'public'/(q+'.json'),album)
    for p in (out/'public').glob('Q*.json'):
        if p.stem not in by: p.unlink()
    return sum(len(x['photos']) for x in by.values()),len(by)

def save(conn,a,w,ht,size,key,upload,*,admission=None):
    q,h=a['qid'],a['hash']
    group = review_gate.GROUP_BY_KEY.get(q+'/'+h)
    # Record a backfill for this manual release, never completion of an interrupted intake.
    run = 'stream-reviewed-'+group['batch'] if group else 'stream-'+a['run']
    evidence = {k:a[k] for k in ('rawHash','vision','method','run','transformation','artist',
                                  'credit','reviewSha256') if k in a}
    if admission is not None:
        evidence.update(admission)
    with conn.transaction():
        conn.execute("""insert into campus.collection_runs(run_id,trigger_kind,scope,status,started_at,finished_at)
        values (%s,%s,'qids','succeeded',now(),now()) on conflict(run_id) do nothing""",
        (run,'timer' if admission is not None else 'backfill'))
        album=conn.execute("""insert into campus.albums(qid,names,school_name,publish_status,rights_status,latest_run_id,generated_at)
        values (%s,%s,%s,'published','licensed',%s,now()) on conflict(qid) do update set
        publish_status='published',latest_run_id=excluded.latest_run_id,generated_at=now() returning album_id""",(q,J(names[q]),names[q]['en'],run)).fetchone()[0]
        pid=conn.execute("""insert into campus.photos(album_id,qid,sha256,original_format,processed_format,width,height,bytes,
        storage_backend,storage_key,cdn_url,caption,score,rights_status,publish_status,title,commons_page,source_url,author,license,license_url,run_id,evidence)
        values (%s,%s,%s,'jpeg','webp',%s,%s,%s,'seaweed',%s,%s,%s,%s,'licensed','published',%s,%s,%s,%s,%s,%s,%s,%s) returning photo_id""",
        (album,q,h,w,ht,size,key,upload.DEFAULT_CDN+'/unirank-campus/'+key,J(a['caption']),J(a['scores']),a['title'],a['source'],a['original'],a['author'],a['license'],a['licenseUrl'],run,J(evidence))).fetchone()[0]
        conn.execute("""insert into campus.sources(photo_id,provider,source_url,commons_page,author,license,license_url,original_url,metadata,note)
        values (%s,'commons-wikimedia',%s,%s,%s,%s,%s,%s,%s,%s)""",(pid,a['source'],a['source'],a.get('artist',a['author']),a['license'],a['licenseUrl'],a['original'],J({'rawHash':a['rawHash']}),a['transformation']))

def tick_limit(limit):
    return min(limit, 24)


STATIC_RELEASE = 'catalog-20260913T072051Z'
STATIC_KEYS = 'cc1821937bf6dcb19d00cbfb15badf5d36d2c0b21d44c22d9f5f292693471125'
# The omission applied by src/lib/campus-display.mjs in be09d38. Keep the
# withdrawn identity in the original baseline for exact and perceptual dedup.
OMITTED = ('Q1136829','627514a2898abf8bca395ea88adb6674a5493b9ed1e633c0fb3112fa6e42dfe3')


def static_inventory(base):
    visible = collections.defaultdict(set)
    for row in base:
        if row.get('set') == 'live-f65cfe6':
            visible[row['qid']].add(row['hash'])
    if release == STATIC_RELEASE:
        keys = sorted(q+'/'+h for q, hashes in visible.items() for h in hashes)
        if review_gate.digest(keys) != STATIC_KEYS or OMITTED[1] not in visible[OMITTED[0]]:
            raise ValueError('static display scope changed')
        visible[OMITTED[0]].remove(OMITTED[1])
    return visible


@contextmanager
def signing_entries(queue, *, agent):
    """Keep existing catalogs intact. Revoke only our own unused new entries."""
    reg = read(catalog/'registry.json')
    provisional = {}
    try:
        for a, *_ in queue:
            q, h = a['qid'], a['hash']
            file = catalog/reg.setdefault(q, {'catalog':q+'.json','name':names[q]['en']})['catalog']
            items = read(file) if file.exists() else []
            desired = dict(hash=h, reviewed=True, license=a['license'], licenseValid=True,
                           source=a['source'])
            matching = [i for i in items if i['hash'] == h]
            if matching:
                if agent and (len(matching) != 1 or
                              any(matching[0].get(k) != v for k, v in desired.items())):
                    raise ValueError('signing catalog conflict')
                continue
            if agent:
                provisional[q, h] = (file, desired)
            write(file, [*items, desired])
        write(catalog/'registry.json', reg)
        yield provisional
    finally:
        # No signer access survives a detected source change or a failed
        # upload from this attempt. Preserve entries present before the pass.
        for file, entry in provisional.values():
            if file.exists():
                current = read(file)
                if entry in current:
                    current.remove(entry)
                    write(file, current)


def check_outgoing(folder, active, a, asset, intake, metadata):
    future_cycle.check_activation(folder, active)
    pin = active['frozenSha256']
    if ((folder/'future.sha256').read_text(encoding='ascii').strip() != pin or
            digest(folder/'future.json') != pin):
        raise ValueError('outgoing boundary drift')
    future_cycle.verify_intake(stage, a, intake, metadata)
    if digest(asset) != a['hash']:
        raise ValueError('outgoing webp drift')
    return dict(mode=future_cycle.MODE, intakeSha256=intake, boundarySha256=pin,
                visionReceiptSha256=a['visionReceiptSha256'], captionSha256=a['captionSha256'],
                metadataSha256=metadata, metadataKey=a['metadataKey'], bodyKey=a['bodyKey'],
                pageid=a['pageid'], sha1=a['sha1'])


def run(limit, *, selection_root=None):
    apply=limit>0
    if apply and selection_root is not None:
        raise ValueError('staged selection is read-only')
    stats=collections.Counter()
    with db.connect('rw' if apply else 'ro') as conn:
        conn.autocommit=True
        if apply:
            withdraw(conn)
        base=read(stage/'baseline.json')
        seen={x['hash'] for x in base}
        sources={review_gate.source_key(x['source']) for x in base if x.get('source')}
        prior=conn.execute("select sha256,commons_page,evidence->>'rawHash',run_id from campus.photos").fetchall()
        seen.update(x[0] for x in prior)
        sources.update(review_gate.source_key(x[1]) for x in prior if x[1])
        raw={x[2] for x in prior}
        published={x[0] for x in prior if (x[3] or '').startswith('stream-')}
        schools = review_gate.Schools(names)
        folder, active = future_cycle.selection(out if selection_root is None else selection_root)
        inventory = static_inventory(base)
        # Only visible photos consume slots. Keep *all* database rows in the
        # separate history above so withdrawals cannot be requeued or recoded.
        for q, album in expected_albums(conn).items():
            inventory[q].update(photo['hash'] for photo in album['photos'])
        future = None
        if 'mode' in active:
            if active['rankingSha256'] != coverage['ranking_sha256'] or active['release'] != release:
                raise ValueError('ranking drift')
            pending = {}
            review = {}
            metadata_pins = {}
            future = future_cycle.select(stage,folder,active,base,schools,inventory,published,
                                         excluded,stats,check,review,metadata_pins=metadata_pins)
            stats['agentEligible'] = len(future)
            stats['agentDeferred'] = len(review)
            if apply:
                # Local reason codes only. These do not open jobs or grant publication.
                write(folder/'deferred.json',review)
            limit = tick_limit(limit)
        else:
            pending = review_gate.remaining(active, inventory, coverage['ranking_sha256'], release,
                                            folder=folder, published=published)
        queue=[]
        retry_path=out/'retry.json'
        retry=read(retry_path) if apply and retry_path.exists() else {}
        retry={k:v for k,v in retry.items() if k not in published}
        files=sorted((stage/'accepted').glob('Q*/*.json'),key=lambda p:p.stat().st_mtime,reverse=True)
        paths = files if future is None else [stage/'accepted'/(k+'.json') for k in future]
        for p in paths:
            try:
                a=read(p)
                q,h=a['qid'],a['hash']
                if future is not None:
                    if q+'/'+h not in future: continue
                    if review_gate.digest(a) != future[q+'/'+h]: raise ValueError('intake changed')
                if (q,h) in excluded: stats['excluded']+=1; continue
                if h in published: continue
                if h!=p.stem or q!=p.parent.name or not re.fullmatch(r'(cycle|fill10)-[a-zA-Z0-9-]+',a['run']): raise ValueError()
                source = review_gate.source_key(a['source'])
                if h in seen or source in sources or a['rawHash'] in raw: stats['duplicate']+=1; continue
                proof = pending.get(q+'/'+h)
                reason=check(a,names,proof,schools)
                if reason!='ok': stats[reason]+=1; continue
                # During a reviewed release, even newly discovered exact-name
                # matches must never fill a failed or withdrawn review slot.
                if proof is None and future is None: stats['unreviewed']+=1; continue
                if future is not None:
                    future_cycle.verify_intake(stage, a, future[q+'/'+h], metadata_pins[q+'/'+h])
                if retry.get(h,0)>time.time():
                    stats['waiting']+=1
                    continue
                asset=stage/'webp'/q/(h+'.webp')
                if digest(asset)!=h or digest(stage/'raw'/q/(a['rawHash']+'.jpg'))!=a['rawHash']:raise ValueError()
                with Image.open(asset) as im:
                    if im.format!='WEBP': raise ValueError()
                    im.load()
                    if im.size != (a['width'], a['height']) or asset.stat().st_size != a['bytes']:
                        raise ValueError()
                    queue.append((a,asset,im.width,im.height))
                seen.add(h); raw.add(a['rawHash']);sources.add(source)
            except Exception:
                if future is not None: raise
                stats['invalid']+=1
        if future is not None and len(queue)+stats['waiting'] != len(future):
            raise ValueError('future batch changed')
        if pending and len(queue) != len(pending):
            raise ValueError('reviewed batch incomplete')
        if apply and len(queue)>limit:
            stats['waiting']+=len(queue)-limit
            queue=queue[:limit]
        print(stats,len(queue),flush=True)
        if not apply:
            return dict(eligible=len(queue), stats=dict(stats))
        count,schools=project(conn)
        def update():
            write(retry_path,retry)
            write(out/'stats.json',dict(stats,retrying=len(retry),checked=int(time.time()),total=len(files),published=count,schools=schools,pending=len(queue)-stats['added']+stats['waiting']))
        update()
        if not queue:return
        from .collection import upload
        with signing_entries(queue, agent=future is not None) as provisional:
            time.sleep(11)
            token=Path(os.environ["CAMPUS_SIGN_TOKEN_FILE"]).read_text().strip()
            for a,asset,w,ht in queue:
                try:
                    admission = None
                    if future is not None:
                        key = a['qid']+'/'+a['hash']
                        admission = check_outgoing(folder, active, a, asset, future[key], metadata_pins[key])
                    result=upload.upload_photo(qid=a['qid'],entry=dict(a,reviewed=True),asset=asset,signer=os.getenv("CAMPUS_SIGNER", upload.DEFAULT_SIGNER),token=token,cdn_base=os.getenv("CAMPUS_CDN_BASE", upload.DEFAULT_CDN))
                    if result.get('cdnSha256')!=a['hash'] or result['key']!=a['qid']+'/'+asset.name: raise RuntimeError(result['status'])
                    save(conn,a,w,ht,asset.stat().st_size,result['key'],upload,admission=admission)
                    provisional.pop((a['qid'],a['hash']), None)
                    count,schools=project(conn)
                    retry.pop(a['hash'],None)
                    stats['added']+=1
                except Exception as ex:
                    print(a['qid'],type(ex).__name__,str(ex).splitlines()[0][:100] if isinstance(ex,db.psycopg.Error) else 'verification failed',flush=True)
                    retry[a['hash']]=time.time()+900
                    stats['errors']+=1
                update()
                if stats['errors']: break
        if stats['errors']:sys.exit(1)

def configure():
    global coverage, release, names
    coverage=read(stage/'coverage.json')
    release=coverage['release']
    ranking=root/'release/public/data'/release/'ranking.json'
    if digest(ranking)!=coverage['ranking_sha256']: raise RuntimeError('ranking drift')
    names={a['id']:a['names'] for a in read(ranking)['universities']}


if __name__=='__main__':
    import fcntl
    configure()
    limit=int(sys.argv[1]) if len(sys.argv)>1 else 0
    if limit:
        (out/'public').mkdir(parents=True,exist_ok=True)
        lock=(out/'lock').open('a')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    run(limit)

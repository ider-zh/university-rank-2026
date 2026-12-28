"""Offline integration against the isolated news rehearsal. Never starts a sampler service."""
from contextlib import ExitStack
from copy import deepcopy
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend/status"))
import collect
import workflows
import serve

NEWS = ROOT/"backend/news/data/isolated"


def projection(tmp):
    with collect.readonly(NEWS/"discovery.sqlite") as db:
        assert db.in_transaction and db.execute("PRAGMA query_only").fetchone()==(1,)
        stamp = db.execute("SELECT updatedAt FROM discovery_coverage WHERE id=1").fetchone()[0]
        now = stamp//1000+1
        expected = db.execute("""SELECT sum(calls),sum(inputTokens+outputTokens) FROM discovery_events
            WHERE finishedAt IS NOT NULL""").fetchone()
        assert expected==(3,186), "Use the isolated three-event rehearsal"
    labels={}
    with ExitStack() as stack:
        stack.enter_context(patch.object(collect,"NEWS",NEWS))
        stack.enter_context(patch.object(collect,"STATE",tmp))
        stack.enter_context(patch.object(collect,"MODULES",{}))
        stack.enter_context(patch.object(collect,"service",return_value=1))
        for name in ("photos","slots","news","translation"):
            stack.enter_context(patch.object(collect,name,return_value={"total":0,"backlog":0}))
        for name in ("ranking","profiles","photos","translation"):
            stack.enter_context(patch.object(workflows,name,return_value={"state":"idle"}))
        raw = collect.snapshot(now,labels)
    path=tmp/"snapshot.json"
    collect.save_snapshot(path,raw,labels)
    flow=raw["workflows"]["discovery"]
    assert [i["school"] for i in flow["recent"]]==["Q10387830","Q1605513","Q604629"]
    assert [i["school"] for i in flow["queued"]]==["Q1542386","Q3183295","Q491511"]
    assert [i["school"] for i in flow["current"]]==["Q500154"]
    assert len(labels)==7
    release=json.loads((ROOT/"src/data/catalog.json").read_bytes())["release"]
    ranked=json.loads((ROOT/"public/data"/release/"ranking.json").read_bytes())["universities"]
    static={r["id"]:[r["names"].get("zh",""),r["names"]["en"]] for r in ranked}
    pinned=tmp/"workflow-labels.json"
    pinned.write_bytes(json.dumps(static,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode())
    assert serve.schools(pinned)==static and not set(labels).intersection(static)
    with patch.object(serve.ReadOnly,"snapshot",path),patch.object(serve,"time") as clock:
        clock.time.return_value=now
        with serve.ThreadingHTTPServer(("127.0.0.1",0),serve.ReadOnly) as http:
            thread = threading.Thread(target=http.serve_forever,daemon=True)
            thread.start()
            try:
                for method,endpoint,status in [
                    ("GET","/news-labels.json",404),("POST","/api/v1/operations",405),
                    ("HEAD","/api/v1/operations",200),("GET","/api/v1/operations",200)]:
                    conn=HTTPConnection(*http.server_address,timeout=5)
                    conn.request(method,endpoint)
                    response=conn.getresponse()
                    assert response.status==status
                    body=response.read()
                    conn.close()
            finally:
                http.shutdown()
                thread.join()
    assert not re.search(rb'Q[0-9]+|leaseUntil|newsLabelsHash|catalog-|evidence|leaseToken|https?://',body)
    payload=json.loads(body)
    assert payload["workflows"]["website"]["state"]=="unconnected"
    f=payload["workflows"]["discovery"]
    assert [f[k] for k in ("total","completed","sources","backlog","retries","active")]==[9696,976,93,8692,916,1]
    assert (f["calls"],f["tokens"])==expected
    assert f["meteredCalls"]==3 and sum(f["hours"])==3
    for key in ("current","recent","queued"):
        assert all(i["school"]["zh"] and i["school"]["en"] for i in f[key])
    assert [payload["data"]["discovery"][k] for k in ("tasks","ok","backlog")]==[976,93,8692]
    print("Read-only HTTP projection verified",expected,"labels",len(labels))
    return payload


def browser_test(payload):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        page=browser.new_page(offline=True,service_workers="block")
        errors=[]
        page.on("pageerror",lambda error: errors.append(str(error)))
        base="https://status.invalid"
        api="https://api.unirank.net/api/v1/operations"
        local={base+"/system/"+name:(ROOT/"public/system"/name).read_bytes()
               for name in ("status.html","panel.js","panel.css")}
        api_down=[False]
        def route(request):
            url=request.request.url.split("?")[0]
            if url==api:
                if api_down[0]:
                    request.abort()
                else:
                    request.fulfill(json=payload,headers={"Access-Control-Allow-Origin":base})
            elif url in local:
                request.fulfill(body=local[url],content_type={"html":"text/html; charset=utf-8",
                    "js":"application/javascript; charset=utf-8","css":"text/css"}[url.split(".")[-1]])
            else:
                request.abort()
        page.route("**/*",route)
        page.goto(base+"/system/status.html")
        for index,(name,state) in enumerate((
            ("Research Agent 工作流","未接入"),
            ("Research Agent Workflow","Not connected"),
            ("リサーチエージェントのワークフロー","未接続"),
        )):
            page.locator("select").select_option(str(index))
            research=page.locator('[data-flow="website"]')
            assert name in research.inner_text()
            assert state in research.inner_text()
            research.click()
            assert name in page.locator("#detail").inner_text()
        missing=payload["workflows"].pop("website")
        page.reload()
        page.locator("select").select_option("1")
        research=page.locator('[data-flow="website"]')
        assert "Research Agent Workflow" in research.inner_text()
        assert "Unavailable" in research.inner_text()
        payload["workflows"]["website"]=missing
        api_down[0]=True
        page.reload()
        page.locator("select").select_option("1")
        assert "Status unavailable" in page.locator("#indicator").inner_text()
        assert page.locator('[role="alert"]').is_visible()
        assert page.locator('[data-retry]').is_enabled()
        api_down[0]=False
        page.locator('[data-retry]').click()
        assert page.locator('[data-flow="website"]').is_visible()
        page.locator('[data-flow="discovery"]').click(timeout=20000)
        for width in (1366,390):
            page.set_viewport_size({"width":width,"height":900})
            for index,name in enumerate(("新闻源发现","News source discovery","ニュース配信元の探索")):
                page.locator("select").select_option(str(index))
                detail=page.locator("#detail").inner_text()
                assert all(txt in detail for txt in (name,"9,696","976","93","916","186"))
                flow=payload["workflows"]["discovery"]
                for section in ("current","recent","queued"):
                    for item in flow[section]:
                        assert item["school"]["zh" if index==0 else "en"] in detail
                assert "1 / 8,692" in page.locator('[data-flow="discovery"]').inner_text()
                assert not re.search(r"Q[0-9]+|undefined|NaN",page.locator("body").inner_text())
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        # c4b0849 had no enqueued, sources or usage counters. Pre-discovery responses
        # may omit the entire row. Both must still render the rest of the panel.
        old=deepcopy(payload["workflows"]["discovery"])
        for k in ("coverageAt","sources","calls","meteredCalls","tokenHours"):
            old.pop(k,None)
        old["tokens"]=None
        payload["workflows"]["discovery"]=old
        page.reload()
        page.locator('[data-flow="discovery"]').click(timeout=20000)
        assert "186" not in page.locator("#detail").inner_text()
        payload["workflows"].pop("discovery")
        page.reload()
        page.locator('[data-flow="translation"]').click(timeout=20000)
        assert not errors, errors
        browser.close()
    print("Offline Chromium verified zh/en/ja, desktop/mobile and legacy shapes")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as directory:
        browser_test(projection(Path(directory)))

"""Run from the repo root with Playwright Chromium. --live verifies Pages."""
from pathlib import Path
import json
import sys
import os
import time
from urllib.parse import urlsplit
import tempfile
from playwright.sync_api import sync_playwright

LIVE = "--live" in sys.argv
ORIGIN = "https://www.unirank.net"
URL = ORIGIN+"/system/status"
API = "https://api.unirank.net/api/v1/operations"
ROOT = Path(__file__).resolve().parents[2]/"frontend/public"


def check(browser,width):
    page=browser.new_page(viewport=dict(width=width,height=920))
    errors=[]
    page.on("pageerror",lambda e:errors.append(type(e).__name__))
    calls=[]
    page.on("response",lambda r:calls.append(r.status) if r.url==API else None)
    if not LIVE:
        if __package__:
            from .serve import response as project
        else:
            from serve import response as project
        with tempfile.TemporaryDirectory() as tmp:
            now = int(time.time())
            path = Path(tmp)/"snapshot.json"
            flow = dict(at=now,start=now-300,heartbeat=now,total=6,completed=3,published=2,
                        empty=1,deferred=0,failed=0,full=1,partial=1,people=18,
                        stage="vision",state="running",claimed=28,checked=21,costMicros=125000,
                        offline=dict(at=now,start=now-400,heartbeat=now-350,state="done",
                                     stage="rank",total=28,official=18,pools=27))
            path.write_text(json.dumps({"workflows":{"alumni":flow}}))
            payload = project(path, now)

        def offline(route):
            url = urlsplit(route.request.url)
            if route.request.url == API:
                return route.fulfill(json=payload, headers={"Access-Control-Allow-Origin": ORIGIN})
            if url.netloc == urlsplit(ORIGIN).netloc and url.path in {
                "/system/status","/system/panel.js","/system/panel.css","/unirank.svg","/favicon.svg"
            }:
                path = "system/status.html" if url.path == "/system/status" else url.path[1:]
                return route.fulfill(path=ROOT/path)
            route.abort()
        page.route("**/*", offline)
    response=page.goto(URL)
    assert response.status==200
    if LIVE:
        assert response.headers["x-robots-tag"]=="noindex, nofollow"
    assert page.locator('meta[name=robots]').get_attribute('content')=='noindex, nofollow'
    page.wait_for_selector(".agent")
    assert page.locator('[data-flow="alumni"]').count()==0
    assert page.locator('[data-flow="website"]').count()==0
    if not LIVE:
        page.locator('[data-flow="ranking"]').click()
    page.screenshot(path=Path(tempfile.gettempdir())/f"status107-{width}.png",full_page=True)
    for lang in ("1","2","0"):
        page.select_option("select",lang)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.locator("a").evaluate_all("(links,api)=>links.every(a=>a.href===api)", API)
        assert page.locator(".agent").count()==3
        if not LIVE:
            body_text = page.locator("body").inner_text()
            assert "官网与多源采集" not in body_text
            details = page.locator("#detail").inner_text()
            assert ("Wikipedia 排名参数", "Wikipedia ranking data", "Wikipedia ランキング指標")[int(lang)] in details
        assert "undefined" not in page.locator("body").inner_text()
    assert "候选产出" in page.locator("body").inner_text()
    if LIVE and width>600:
        before=len(calls)
        page.wait_for_timeout(32500)
        assert len(calls)>before
    page.reload()
    page.wait_for_selector(".agent")
    assert calls and all(code==200 for code in calls)
    page.route(API,lambda route:route.abort())
    page.reload()
    page.wait_for_selector("#indicator.warn")
    assert page.locator("strong").count()==0 and not errors
    print(width,"px",len(calls),"successful requests, three locales, reload, offline OK")
    page.close()


if __name__=="__main__":
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(channel=os.getenv("PLAYWRIGHT_CHANNEL"))
        for size in (1440,390,320):
            check(browser,size)
        browser.close()

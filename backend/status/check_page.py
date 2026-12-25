"""Run from the repo root with Playwright Chromium. --live verifies Pages."""
from pathlib import Path
import sys
import tempfile
from playwright.sync_api import sync_playwright

LIVE = "--live" in sys.argv
ORIGIN = "https://www.unirank.net"
URL = ORIGIN+"/system/status"
API = "https://api.unirank.net/api/v1/operations"
ROOT = Path("public")


def check(browser,width):
    page=browser.new_page(viewport=dict(width=width,height=920))
    errors=[]
    page.on("pageerror",lambda e:errors.append(type(e).__name__))
    calls=[]
    page.on("response",lambda r:calls.append(r.status) if r.url==API else None)
    if not LIVE:
        if "--fixture" in sys.argv:
            page.route("**/*",lambda route:route.abort())
            page.route(API,lambda route:route.fulfill(
                headers={"Access-Control-Allow-Origin": ORIGIN},
                json={"v":1,"time":57601,"data":{"research":{
                    "state":"ok","tasks":1,"ok":1,"active":0,"backlog":2,"heartbeat":57600}}}))
        for path in ("system/status","system/panel.js","system/panel.css","unirank.svg"):
            local=ROOT/(path+".html" if path.endswith("status") else path)
            page.route(ORIGIN+"/"+path+"*",lambda route,request,f=local:route.fulfill(path=f))
    response=page.goto(URL)
    assert response.status==200
    if LIVE:
        assert response.headers["x-robots-tag"]=="noindex, nofollow"
    assert page.locator('meta[name=robots]').get_attribute('content')=='noindex, nofollow'
    page.wait_for_selector(".agent")
    page.screenshot(path=Path(tempfile.gettempdir())/f"status107-{width}.png",full_page=True)
    for lang in ("1","2","0"):
        page.select_option("select",lang)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert page.locator("a").count()==0
        assert page.locator(".agent").count()==4
        assert page.locator(".agent").last.locator("h3").inner_text() == (
            "院校研究", "University research", "大学調査")[int(lang)]
        assert "undefined" not in page.locator("body").inner_text()
    assert "候选产出" in page.locator("body").inner_text()
    if LIVE and width>600:
        before=len(calls)
        page.wait_for_timeout(32500)
        assert len(calls)>before
    page.reload()
    page.wait_for_selector(".agent")
    assert all(code==200 for code in calls)
    page.route(API,lambda route:route.abort())
    page.reload()
    page.wait_for_selector("#indicator.warn")
    assert page.locator("strong").count()==0 and not errors
    print(width,"px",len(calls),"successful requests, three locales, reload, offline OK")
    page.close()


if __name__=="__main__":
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(channel="chrome" if "--chrome" in sys.argv else None)
        for size in (1440,390,320):
            check(browser,size)
        browser.close()

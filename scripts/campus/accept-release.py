"""Exercise the production output locally with Playwright Chromium."""
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

DIST = Path(os.getenv("UNIRANK_TEST_DIST", "dist")).resolve()
OUT = Path("reports/screenshots/campus-release")
RELEASE = json.loads(Path("src/data/catalog.json").read_text(encoding="utf8"))["release"]
MEDIA = f"/media/{RELEASE}/campus/"
CDN = "https://cdn.knogen.com:10444/buckets/unirank-campus/Q13371/"
HEADERS = (DIST / "_headers").read_text(encoding="utf8").splitlines()
SHOTS = {"Q13371": "harvard", "Q41506": "stanford", "Q49108": "mit",
         "Q174570": "lse", "Q193727": "jhu"}
HEADINGS = {"zh": "校园相册", "en": "Campus gallery", "ja": "キャンパスギャラリー"}


class LocalFiles(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def end_headers(self):
        for lang in ("zh", "en"):
            prefix = f"/{lang}/university/"
            if self.path.startswith(prefix):
                key, value = HEADERS[HEADERS.index(prefix + "*") + 1].strip().split(": ", 1)
                assert key == "Content-Security-Policy" and "https://cdn.knogen.com:10444" in value
                self.send_header(key, value)
        super().end_headers()

    def handle(self):
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass  # Navigation cancels other page assets.


def run(browser, base):
    OUT.mkdir(parents=True, exist_ok=True)
    albums = {f.stem: json.loads(f.read_text(encoding="utf8"))["photos"]
              for f in (DIST / MEDIA.strip("/")).glob("Q*.json")}
    assert len(albums) == 30 and sum(map(len, albums.values())) == 48
    page = browser.new_page(viewport={"width": 1440, "height": 1100}, reduced_motion="reduce",
                            has_touch=True)
    page.set_default_timeout(15000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    offline = False
    attempts = []
    evidence = {}

    def network(route):
        url = route.request.url
        if url.startswith(CDN):
            attempts.append(url)
            if offline:
                return route.abort("internetdisconnected")
            return route.continue_()
        if url.startswith(base + "/"):
            return route.continue_()
        return route.abort()

    page.route("**/*", network)
    gallery = page.locator("#gallery")
    tiles = gallery.locator("button[aria-haspopup=dialog]")
    dialog = gallery.locator("dialog")

    def visit(qid, locale="zh", static=False, empty=False):
        attempts.clear()
        path = f"/{locale}/university/" + (qid + "/" if static else "?id=" + qid)
        with page.expect_response(base + MEDIA + qid + ".json") as request:
            assert page.goto(base + path, wait_until="domcontentloaded").ok
        page.locator("h1").first.wait_for()
        assert page.title() == page.locator("h1").first.inner_text() + " · UniRank", (qid, page.title())
        if empty:
            page.wait_for_load_state("networkidle")
            assert gallery.count() == 0
            return
        photos = albums[qid]
        assert request.value.ok and request.value.json()["photos"] == photos
        gallery.wait_for()
        assert gallery.locator("h2").inner_text() == HEADINGS[locale]
        assert tiles.count() == len(photos)
        assert gallery.locator("a").get_attribute("href") == f"/{locale}/image-credits/#{qid}"
        assert gallery.locator("p").first.inner_text() == str(len(photos))
        images = tiles.locator("img")
        images.evaluate_all("imgs => imgs.forEach(i => i.loading='eager')")
        page.wait_for_function("""n => {
            const imgs = [...document.querySelectorAll('#gallery [aria-haspopup] img')];
            return imgs.length === n && imgs.every(i => i.complete && i.naturalWidth);
        }""", arg=len(photos), timeout=60000)
        urls = images.evaluate_all("""async imgs => Promise.all(imgs.map(async i => {
            await i.decode(); return i.currentSrc;
        }))""")
        primary = [CDN + p["hash"] + ".webp" for p in photos] if qid == "Q13371" else []
        assert set(attempts) == set(primary), (qid, attempts)
        assert urls == (primary if primary and not offline else [base + p["url"] for p in photos])
        for photo, url in zip(photos, urls):
            row = evidence.setdefault(photo["hash"], {"qid": qid})
            row["offline" if offline else "online"] = "cdn" if url.startswith(CDN) else "local"
        return photos

    def interact(photos):
        for i, (lang, heading) in enumerate(HEADINGS.items()):
            gallery.locator(f'button[lang="{lang}"]').click()
            assert gallery.locator("h2").inner_text() == heading
            captions = [p["caption"][i] or p["caption"][1] or p["caption"][0] or p["caption"][2]
                        for p in photos]
            alts = [c if p["total"] is None else f"{c} · {p['total']}/100"
                    for c, p in zip(captions, photos)]
            assert tiles.locator("img").evaluate_all("imgs => imgs.map(i=>i.alt)") == alts
            tiles.first.click()
            dialog.wait_for()
            for n in range(len(photos)):
                assert dialog.locator("#gallery-detail").inner_text() == captions[n]
                assert dialog.locator("img").get_attribute("alt") == alts[n]
                assert dialog.locator("img").get_attribute("src") == photos[n]["url"]
                assert dialog.locator("[aria-live]").inner_text() == f"{n+1} / {len(photos)}"
                page.keyboard.press("ArrowRight")
            assert dialog.locator("[aria-live]").inner_text() == f"1 / {len(photos)}"
            page.keyboard.press("Escape")
            dialog.wait_for(state="hidden")
            assert tiles.first.evaluate("b => document.activeElement === b")
        gallery.locator('button[lang="zh"]').click()

    responses = {}
    page.on("response", lambda r: responses.update({r.url: r}) if r.url.startswith(CDN) else None)
    photos = visit("Q13371", static=True)
    assert len(responses) == 16
    for photo in photos:
        result = responses[CDN + photo["hash"] + ".webp"]
        assert result.status == 200 and sha256(result.body()).hexdigest() == photo["hash"]
    tiles.first.click()
    dialog.wait_for()
    assert dialog.locator("img").evaluate("async i => { await i.decode(); return i.currentSrc }") == CDN + photos[0]["hash"] + ".webp"
    page.keyboard.press("Escape")
    print("Harvard CDN 16/16 decoded, SHA-256 matched", flush=True)

    for qid in albums:
        offline = qid == "Q13371"
        photos = visit(qid)
        interact(photos)
        if qid in SHOTS:
            for width, height, label, columns in [(1440, 1100, "desktop", 5), (390, 844, "mobile", 2)]:
                page.set_viewport_size({"width": width, "height": height})
                assert tiles.first.evaluate(
                    "b => getComputedStyle(b.parentElement).gridTemplateColumns.split(' ').length") == columns
                assert gallery.evaluate("e => e.scrollWidth <= e.clientWidth && e.clientWidth <= innerWidth")
                page.mouse.move(0, 0)
                gallery.screenshot(path=OUT / f"{SHOTS[qid]}-{label}.png", animations="disabled")
            tiles.first.tap()
            dialog.wait_for()
            assert dialog.locator("#gallery-detail").inner_text() == photos[0]["caption"][0]
            dialog.locator('[aria-label="关闭"]').tap()
            dialog.wait_for(state="hidden")
            page.set_viewport_size({"width": 1440, "height": 1100})
            visit(qid, "en")
        print(qid, len(photos), "SPA OK", flush=True)
    offline = True
    for locale in ["zh", "en"]:
        for qid in ["Q13371", "Q41506", "Q16952", "Q16955", "Q34433"]:
            visit(qid, locale, static=True)
        visit("Q738236", locale, static=True, empty=True)
        visit("Q738236", locale, empty=True)
        page.goto(base + f"/{locale}/image-credits/", wait_until="domcontentloaded")
        credits = page.locator("h3 + ol li").evaluate_all("""rows => rows.map(row => ({
            text: row.innerText, id: row.id,
            links: [...row.querySelectorAll('a')].map(a => [a.innerText, a.href])
        }))""")
        assert len(credits) == 48
        by_id = {r["id"]: r for r in credits}
        for qid, photos in albums.items():
            for i, photo in enumerate(photos):
                for j, credit in enumerate(photo["credits"]):
                    row = by_id[f"{qid}-{i}-{j}"]
                    assert credit["author"] in row["text"]
                    assert [credit["license"], credit["licenseUrl"]] in row["links"]
    page.route("**/campus/Q13371.json", lambda r: r.fulfill(json={
        "id": "Q13371", "schemaVersion": 1, "release": RELEASE, "photos": []
    }), times=1)
    visit("Q13371", empty=True)
    # Simulate failure of the CDN and the local copy of the second tile.
    # It appears once (the initially hidden dialog uses the first image).
    broken = albums["Q13371"][1]
    local_requests = []
    def fail_local(route):
        local_requests.append(route.request.url)
        route.abort("failed")
    page.route(base + broken["url"], fail_local)
    attempts.clear()
    page.goto(base + "/zh/university/?id=Q13371", wait_until="networkidle")
    tile = tiles.nth(1).locator("img")
    tile.scroll_into_view_if_needed()
    page.wait_for_function("""url => {
        const i = document.querySelectorAll('#gallery [aria-haspopup] img')[1];
        return i && i.src === url && i.complete && !i.naturalWidth;
    }""", arg=base + broken["url"])
    gallery.locator('button[lang="ja"]').click()
    page.wait_for_load_state("networkidle")
    assert attempts.count(CDN + broken["hash"] + ".webp") == 1
    assert len(local_requests) == 1
    assert len(evidence) == 48
    for row in evidence.values():
        if row["qid"] == "Q13371":
            assert row["online"] == "cdn" and row["offline"] == "local"
        else:
            assert row["online"] == "local"
    Path("test-results").mkdir(exist_ok=True)
    Path("test-results/release-sources.json").write_text(json.dumps(evidence, indent=2), encoding="utf8")
    assert not errors, errors
    print("PASS: 30 SPA galleries, 48 photos, 3 languages, 5 static galleries, empty states, credits, 10 screenshots, 16 CDN hashes and 16 offline fallbacks")


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(LocalFiles, directory=str(DIST))) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                run(browser, f"http://127.0.0.1:{server.server_port}")
            finally:
                browser.close()
                server.shutdown()

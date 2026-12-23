"""Run from the repository root with Python Playwright and Chromium. No network or site build."""
import json
import subprocess

from playwright.sync_api import sync_playwright


def main():
    script = subprocess.check_output(["node", "-e", """
        const result = require('esbuild').buildSync({
          stdin: {contents: `
            import {createRoot} from 'react-dom/client';
            import SchoolGallery from './src/components/SchoolGallery.tsx';
            const root = createRoot(document.getElementById('app'));
            window.showSchool = (id, locale) => root.render(<SchoolGallery id={id} release="test" locale={locale}/>);
          `, resolveDir: process.cwd(), loader: 'tsx'},
          define: {'import.meta.env':'{}', 'process.env.NODE_ENV':'"production"'},
          jsx:'automatic', bundle:true, write:false,
        });
        process.stdout.write(result.outputFiles[0].contents);
    """]).decode("utf8")
    credit = dict(title="Campus", author="Photographer", source="https://commons.wikimedia.org/wiki/File:A.jpg",
                  license="CC BY 4.0", licenseUrl="https://creativecommons.org/licenses/by/4.0")
    photo = dict(caption=["Campus"] * 3, width=1200, height=800, credits=[credit], parts=None,
                 total=None, small=False, low=False)
    calls = []

    def serve(route):
        url = route.request.url
        if url.endswith("/index.html"):
            return route.fulfill(content_type="text/html", body='<div id="app"></div>')
        if url.endswith(".webp"):
            return route.fulfill(content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="80" height="40"/>')
        calls.append(url)
        qid = "Q2" if "Q2" in url else "Q1"
        delta = "/updates/" in url
        hashes = ("bc" if qid=="Q1" else "") if delta else "a"
        photos = [dict(photo, hash=h*64, url=f"/media/test/campus/{qid}/{h*64}.webp") for h in hashes]
        return route.fulfill(content_type="application/json", headers={"access-control-allow-origin": "*"},
                             body=json.dumps(dict(schemaVersion=1, id=qid, release="test", photos=photos)))

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=390,height=844))
        page.route("**/*", serve)
        page.goto("http://localhost/index.html")
        page.clock.install()
        page.add_script_tag(content=script)
        page.evaluate("showSchool('Q1','zh')")
        active = page.locator('#gallery img').first
        toggle = page.locator('#gallery h2 + button')
        page.locator('#gallery button[aria-label="1 / 3"]').wait_for(timeout=4000)
        page.wait_for_timeout(100)

        def step(h):
            page.clock.fast_forward(6100)
            page.wait_for_timeout(75)
            assert h*64 in active.get_attribute("src"), active.get_attribute("src")

        step("b")
        assert "cdn.knogen.com" in active.get_attribute("src")
        step("c")
        step("a")
        assert len(calls) == 2, calls
        toggle.click()
        step("a")
        toggle.click()
        step("b")
        active.hover()
        step("b")
        page.mouse.move(0, 0)
        active.locator("..").focus()
        step("b")
        active.locator("..").evaluate("e=>e.click()")
        page.locator('dialog[open]').wait_for(timeout=2000)
        step("b")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Escape")
        step("c")
        page.emulate_media(reduced_motion="reduce")
        page.evaluate("showSchool('Q1','ja')")
        page.wait_for_timeout(100)
        assert "\u518d\u751f" in toggle.inner_text()
        page.evaluate("document.activeElement.blur()")
        step("c")
        page.evaluate("showSchool('Q2','en')")
        page.wait_for_timeout(150)
        assert not toggle.count()
        step("a")
        browser.close()


if __name__ == "__main__":
    main()

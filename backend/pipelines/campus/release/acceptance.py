"""Run against the loopback preview only. Requires Playwright Chromium."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = "http://127.0.0.1:4422"
OUT = Path("reports/screenshots/campus-122")
OUT.mkdir(parents=True, exist_ok=True)
STATIC = "/zh/university/Q13371/"
SPA = "/zh/university/?id=Q13371"


def run(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 1100}, has_touch=True,
                            reduced_motion="reduce")
    page.set_default_timeout(45000)
    page.on("pageerror", lambda e: print("page error", e))
    gallery = page.locator("#gallery")
    tiles = gallery.locator("button[aria-haspopup=dialog]")
    dialog = gallery.get_by_role("dialog")

    def visit(path, expected):
        print("GET", path, flush=True)
        with page.expect_response(lambda r: "/campus/" in r.url and r.url.endswith(".json")):
            response = page.goto(ROOT + path, wait_until="domcontentloaded", timeout=120000)
            assert response.status == 200
        if expected:
            gallery.wait_for()
            assert tiles.count() == expected
            gallery.evaluate("""async el => {
              el.scrollIntoView({block:'center', behavior:'instant'});
              await Promise.all([...el.querySelectorAll('img')].map(i => {i.loading='eager';return i.decode()}));
            }""")
            assert "Q13371" not in gallery.inner_text()
        else:
            page.wait_for_load_state("networkidle")
            assert gallery.count() == 0

    def shot(name, section=True):
        target = gallery if section else page
        target.screenshot(path=OUT / (name + ".png"), animations="disabled")

    def columns(width, expected):
        page.set_viewport_size({"width": width, "height": 950})
        assert tiles.first.evaluate("b => getComputedStyle(b.parentElement).gridTemplateColumns.split(' ').length") == expected

    visit(STATIC, 16)
    columns(1440, 5)
    assert any(label in gallery.inner_text() for label in ["待核实", "已验证"])
    shot("harvard-zh")
    original = tiles.first.locator("img").get_attribute("alt")
    assert original.endswith(" · 85/100")
    gallery.get_by_role("button", name="日本語").click()
    assert "キャンパスギャラリー" in gallery.inner_text()
    assert page.url == ROOT + STATIC
    shot("harvard-ja")
    gallery.get_by_role("button", name="中文").click()
    tiles.first.focus()
    page.keyboard.press("Enter")
    dialog.wait_for()
    assert dialog.get_attribute("aria-labelledby") == "gallery-detail"
    assert page.locator("#gallery-detail").inner_text() in original
    page.keyboard.press("ArrowLeft")
    assert "16 / 16" in dialog.inner_text()
    page.keyboard.press("ArrowRight")
    assert "1 / 16" in dialog.inner_text()
    dialog.locator("img").evaluate("img => img.decode()")
    shot("harvard-lightbox", False)
    dialog.evaluate("""el => {
      const swipe = (type,x) => {
        const touch = new Touch({identifier:1,target:el,clientX:x,clientY:100});
        el.dispatchEvent(new TouchEvent(type,{bubbles:true,touches:[touch],changedTouches:[touch]}));
      };
      swipe('touchstart',300); swipe('touchend',40);
    }""")
    assert "2 / 16" in dialog.inner_text()
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")
    assert tiles.first.evaluate("el => document.activeElement === el")
    columns(1100, 4)
    columns(820, 3)
    shot("harvard-tablet")
    columns(390, 2)
    shot("harvard-mobile")
    columns(1440, 5)
    visit("/en/university/Q13371/", 16)
    assert "Campus gallery" in gallery.inner_text()
    shot("harvard-en")
    visit(SPA, 16)
    shot("harvard-spa")
    visit("/zh/university/?id=Q49108", 2)
    assert "校属待核" in tiles.nth(1).inner_text() and "待授权" in gallery.inner_text()
    shot("mit-preview")
    shot("mit-spa-page", False)
    columns(390, 2)
    shot("mit-mobile")
    columns(1440, 5)
    visit("/zh/university/Q41506/", 3)
    assert "小图" in tiles.first.inner_text() and "待授权" in gallery.inner_text()
    shot("stanford-preview")
    columns(390, 2)
    shot("stanford-mobile")
    columns(1440, 5)
    visit("/zh/university/Q738236/", 0)
    shot("nus-no-gallery", False)
    for body in ['null', '{"photos":[]}', '{"schemaVersion":1,"id":"Q13371","release":"catalog-20260913T072051Z","photos":[{}]}',
                 '{"schemaVersion":1,"id":"Q13371","release":"catalog-20260913T072051Z","photos":[]}']:
        page.route("**/campus/Q13371.json", lambda r: r.fulfill(body=body, content_type="application/json"), times=1)
        visit(STATIC, 0)
    page.goto(ROOT + "/zh/image-credits/#Q13371", wait_until="domcontentloaded")
    assert page.locator("h3#Q13371 + ol li").count() == 16
    assert page.locator("h3#Q49108 + ol li").count() == 2
    assert page.locator("h3#Q41506 + ol li").count() == 3
    assert "Q13371" not in page.locator("body").inner_text()
    assert "File:" not in page.locator("body").inner_text()
    assert page.locator("h3 + ol li").count() == 48
    visit("/zh/university/?id=Q174570", 1)
    assert "69/100" in tiles.first.inner_text()
    shot("lse-low-score")
    page.goto(ROOT + "/", wait_until="networkidle")
    assert page.locator("#rankings").count() > 0
    shot("home", False)
    print("PASS: 3 schools, 2 routes, 3 languages, 4 widths, dialog, touch, credits, empty states and home")


if __name__ == "__main__":
    with sync_playwright() as pw:
        chromium = pw.chromium.launch()
        try:
            run(chromium)
        finally:
            chromium.close()

from playwright.sync_api import sync_playwright


def check(password, port=8010, capture=False, username="reviewer"):
    base = f"http://127.0.0.1:{port}"
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.route(
            "**/*",
            lambda r: (
                r.continue_() if r.request.url.startswith(base + "/") else r.abort()
            ),
        )
        page.goto(base + "/login")
        page.fill("[name=username]", username)
        page.fill("[name=password]", password)
        page.press("[name=password]", "Enter")
        page.wait_for_selector("#sidebar-toggle")
        page.keyboard.press("Escape")
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 800})
            page.click("#sidebar-toggle")
            page.click('#workspace-nav a[href="#screener"]')
            page.wait_for_selector("#rankings table")
            if capture:
                page.locator("#screener").screenshot(
                    path=f"research/figures/screening_{width}.png"
                )
            page.click("#sidebar-toggle")
            page.click("#rag-open")
            page.fill("#rag input", "TCS RSI")
            page.press("#rag input", "Enter")
            page.wait_for_selector("#rag-log small")
            assert "44.75" in page.inner_text("#rag-log")
            assert page.eval_on_selector("#rag", "e=>e.scrollWidth<=e.clientWidth")
            if capture:
                page.locator("#rag").screenshot(
                    path=f"research/figures/assistant_{width}.png"
                )
            page.click("#rag button[type=reset]")
            assert not page.inner_text("#rag-log")
            page.keyboard.press("Escape")
            print("Browser passed", width)
        browser.close()

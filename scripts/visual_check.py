"""面板渲染目视检查（dataviz 第7步）：无头 Chromium 截图 + JS 错误捕获 + 交互测试。"""
import json
import os

from playwright.sync_api import sync_playwright

EXE = "/root/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome"
OUT = "/tmp/hourse-shots"
URL = "file:///root/.workspace/hourse/docs/ai/index.html"

os.makedirs(OUT, exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=EXE, headless=True,
                          args=["--no-sandbox", "--force-color-profile=srgb"])
    pg = b.new_page(viewport={"width": 1440, "height": 1000})
    errs = []
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL)
    pg.wait_for_timeout(2500)
    n = pg.eval_on_selector_all("canvas", "els=>els.length")
    pg.screenshot(path=f"{OUT}/light-top.png")
    pg.screenshot(path=f"{OUT}/light-full.png", full_page=True)
    # 交互：过滤 + 口径 + 排序
    pg.select_option("#range-sel", "3")
    pg.select_option("#caliber-sel", "yoy")
    pg.select_option("#rank-sel", "narrow")
    pg.wait_for_timeout(900)
    pg.screenshot(path=f"{OUT}/light-filtered.png")
    # 主题切换
    pg.click("#theme-btn")
    pg.wait_for_timeout(1200)
    theme = pg.evaluate("document.documentElement.getAttribute('data-theme')")
    pg.screenshot(path=f"{OUT}/dark-top.png")
    pg.screenshot(path=f"{OUT}/dark-full.png", full_page=True)
    print(json.dumps({"canvases": n, "theme_after_click": theme, "errors": errs[:10]}, ensure_ascii=False))
    b.close()
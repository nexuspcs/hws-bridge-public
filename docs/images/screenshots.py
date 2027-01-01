#!/usr/bin/env python3
"""Takes the pictures of the dashboard for the docs, with the made-up heater.

cd dashboard && HWS_DEMO=1 HWS_DATA_DIR=/tmp/hws-demo uvicorn hwsdash.main:app --port 8095
python3 docs/images/screenshots.py
"""

import pathlib

from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).parent

with sync_playwright() as play:
    browser = play.chromium.launch()
    for shade in ("light", "dark"):
        for name, kind in (("", {"viewport": {"width": 1180, "height": 900}}), ("-phone", play.devices["iPhone 15"])):
            page = browser.new_context(**{**kind, "device_scale_factor": 1.5, "color_scheme": shade}).new_page()
            page.goto("http://127.0.0.1:8095/")
            page.wait_for_selector("#chart .s-top", state="attached")
            page.evaluate("document.querySelector('#banner').remove()")
            page.wait_for_timeout(3000)  # the colour has come down the tank by then
            page.evaluate("loadHistory()")  # so that the chart ends with the same readings as the tank
            page.wait_for_timeout(300)
            box = page.locator(".hero" if name else ".chart-card").bounding_box()
            size = {"x": 0, "y": 0, "width": page.viewport_size["width"], "height": box["y"] + box["height"] + 8}
            page.screenshot(path=HERE / f"dashboard{name}-{shade}.png", clip=size, full_page=True)
    browser.close()

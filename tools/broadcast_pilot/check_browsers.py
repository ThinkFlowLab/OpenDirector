"""Exercise a running pilot with independent Chromium clients (requires Playwright)."""
import os
import re

from playwright.sync_api import expect, sync_playwright


def advancing(page):
    canvas = page.locator("canvas")
    expect(canvas).to_have_attribute("data-frame", re.compile(r".+"), timeout=20000)
    previous = canvas.get_attribute("data-frame")
    expect(canvas).not_to_have_attribute("data-frame", previous, timeout=15000)


def main():
    producer_url = os.environ["PRODUCER_URL"]
    viewer_url = producer_url.split("/producer", 1)[0] + "/viewer"
    with sync_playwright() as playwright:
        console = playwright.chromium.launch()
        audience = playwright.chromium.launch()
        producer = console.new_page(locale="en-US")
        first = audience.new_page(locale="en-US")
        late = audience.new_page(locale="zh-CN")
        producer.goto(producer_url)
        first.goto(viewer_url)
        advancing(first)
        opening_request = first.locator("canvas").get_attribute("data-frame").split(".")[0]
        host = first.locator("#host").text_content()
        assert host and producer.locator("#host").text_content() == host
        producer.locator("#next").click()
        expect(first.locator("#position")).to_contain_text("2 /")
        late.goto(viewer_url)
        advancing(late)
        new_frame = re.compile(rf"^(?!{re.escape(opening_request)}\.)\d+\.")
        for viewer in (first, late):
            expect(viewer.locator("canvas")).to_have_attribute("data-frame", new_frame, timeout=20000)
        assert first.locator("#segment").text_content() == late.locator("#segment").text_content()
        producer.reload()
        advancing(producer)
        assert producer.locator("#host").text_content() == host
        first.close()
        advancing(late)
        assert late.locator("#host").text_content() == host
        assert late.locator("#controls").is_hidden()
        producer.locator("#end").click()
        late.get_by_text("直播已结束", exact=True).wait_for()
        print("Shared segment, host identity, refresh, viewer departure and show end passed:", host)
        audience.close()
        console.close()


if __name__ == "__main__":
    main()

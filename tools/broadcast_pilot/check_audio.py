"""Check enabling audio partway through the final chunk in Chromium."""
import base64
import json
import math
import re
import struct
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    root = Path(__file__).parent
    origin = "http://127.0.0.1:8210"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(locale="en-US")
        page.route(origin + "/viewer", lambda route: route.fulfill(path=root / "index.html"))
        page.route(origin + "/client.js", lambda route: route.fulfill(path=root / "client.js"))
        page.route(origin + "/tickets/viewer", lambda route: route.fulfill(json={"ticket": "fixture"}))
        jpeg = base64.b64decode(page.evaluate("document.createElement('canvas').toDataURL('image/jpeg').split(',')[1]"))
        rate, seconds = 8000, 6
        pcm = b"".join(struct.pack("<h", round(8192 * math.sin(2 * math.pi * 440 * i / rate)))
                       for i in range(rate * seconds))

        def attach(socket):
            def send_final_chunk(ticket):
                assert ticket == "fixture"
                socket.send(json.dumps(dict(type="show", status="live", host="fixture", position=0,
                                            count=1, segment="Final segment", has_media=True)))
                socket.send(json.dumps(dict(type="chunk", request=1, chunk=0, n_frames=seconds,
                                            fps=1, sample_rate=rate, duration=seconds, offset=1)))
                for _ in range(seconds):
                    socket.send(jpeg)
                socket.send(pcm)
            socket.on_message(send_final_chunk)

        page.route_web_socket("**/ws", attach)
        page.add_init_script("""
            window.audioStarts = [];
            const start = AudioBufferSourceNode.prototype.start;
            AudioBufferSourceNode.prototype.start = function(when, offset, ...rest) {
                const analyser = this.context.createAnalyser();
                this.connect(analyser);
                window.analyser = analyser;
                window.audioStarts.push(offset);
                return start.call(this, when, offset, ...rest);
            };
        """)
        page.goto(origin + "/viewer")
        expect(page.locator("canvas")).to_have_attribute("data-frame", re.compile(r"1\.0\.[2-5]"))
        assert page.evaluate("window.audioStarts.length") == 0
        page.get_by_role("button", name="Enable audio").click()
        page.wait_for_function("""() => {
            if (!window.analyser) return false;
            const samples = new Float32Array(analyser.fftSize);
            analyser.getFloatTimeDomainData(samples);
            return samples.some(value => Math.abs(value) > 0.1);
        }""", timeout=2000)
        offsets = page.evaluate("window.audioStarts")
        assert len(offsets) == 1 and 2 <= offsets[0] < seconds, offsets
        print(f"Final chunk produced audio at {offsets[0]:.3f}s after joining at 1s.")
        browser.close()


if __name__ == "__main__":
    main()

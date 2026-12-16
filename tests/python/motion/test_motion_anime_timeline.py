from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageChops, ImageStat
import pytest

pytestmark = pytest.mark.cpu

from opendirector.application.motion.motion_generation import MotionGeneration
from opendirector.application.motion.motion_web_edit import _lint_motion_composition
from opendirector.application.motion.motion_web_render import (
    MotionInspectSession,
    build_web_motion_render_html,
    find_chrome_binary,
    inspect_web_motion_frames,
    resolve_bundled_static_file,
)
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector_api.motion import motion_routes


def _decode_jpeg_data_url(data_url: str) -> Image.Image:
    assert data_url.startswith("data:image/jpeg;base64,")
    raw = base64.b64decode(data_url.split(",", 1)[1])
    return Image.open(BytesIO(raw)).convert("RGB")


def _mean_abs_diff(im_a: Image.Image, im_b: Image.Image) -> float:
    diff = ImageChops.difference(im_a, im_b)
    stat = ImageStat.Stat(diff)
    return sum(stat.mean) / len(stat.mean)


def _sample_anime_web(*, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "baseWidth": 1920,
        "baseHeight": 1080,
        "theme": {
            "background": "#070B17",
            "backgroundGradientTo": "#101B36",
            "accentColor": "#38BDF8",
            "textColor": "#F4F7FF",
        },
        "html": (
            '<div class="bento-box" data-clip-id="bento-clip" data-track="motion" data-name="Bento" data-start="0.30" data-end="4.50" data-enter="none" data-exit="none">'
            '  <div class="bento-card"></div>'
            '  <div class="bento-card"></div>'
            '  <div class="bento-card"></div>'
            '  <svg class="bento-svg" viewBox="0 0 360 80" fill="none">'
            '    <path class="bento-path" d="M8 68 C 72 64, 118 18, 184 32 C 250 46, 294 12, 352 16" />'
            '  </svg>'
            '</div>'
        ),
        "css": (
            ".bento-box { position: absolute; left: 160px; top: 340px; width: 1600px; height: 420px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 36px; }"
            ".bento-card { height: 260px; border-radius: 24px; background: var(--accent); opacity: 0; }"
            ".bento-svg { grid-column: 1 / -1; width: 360px; height: 80px; }"
            ".bento-path { stroke: var(--ink); stroke-width: 6; stroke-linecap: round; }"
        ),
        "script": (
            'const root = ctx.clip("bento-clip");\n'
            'if (root) {\n'
            '  ctx.timeline("bento-demo", (tl, anime) => {\n'
            '    tl.add(root.querySelectorAll(".bento-card"), {\n'
            '      opacity: [0, 1],\n'
            '      translateY: [60, 0],\n'
            '      scale: [0.88, 1],\n'
            '      duration: 580,\n'
            '      delay: anime.stagger(120),\n'
            '      ease: anime.spring({ bounce: 0.32, duration: 560 }),\n'
            '    }, 0);\n'
            '    const p = root.querySelector(".bento-path");\n'
            '    if (p && anime.svg && typeof anime.svg.createDrawable === "function") {\n'
            '      tl.add(anime.svg.createDrawable(p), { draw: ["0 0", "0 1"], duration: 640, ease: "outCubic" }, 260);\n'
            '    }\n'
            '  }, { clipId: "bento-clip" });\n'
            '}\n'
        ),
        "overrides": overrides or {},
    }


def test_offline_anime_bundle_html_injection_and_http_routes(tmp_path: Path):
    anime_path = resolve_bundled_static_file("assets/motion-templates/anime.min.js")
    assert anime_path is not None and anime_path.is_file()
    assert anime_path.stat().st_size > 20_000

    lic_path = resolve_bundled_static_file("assets/motion-templates/LICENSE")
    assert lic_path is not None and lic_path.is_file()
    lic_text = lic_path.read_text(encoding="utf-8")
    assert "three.js authors" in lic_text
    assert "Julian Garnier" in lic_text

    plain_html = build_web_motion_render_html(
        web={"baseWidth": 1920, "baseHeight": 1080, "theme": {}, "html": '<div data-clip-id="c1">ok</div>', "css": "", "script": ""},
        duration=4.0,
        fps=30,
        media_bindings=[],
    )
    assert "anime.min.js" not in plain_html

    anime_html = build_web_motion_render_html(
        web=_sample_anime_web(),
        duration=4.5,
        fps=30,
        media_bindings=[],
        base_url="http://127.0.0.1:8000",
    )
    assert "anime.min.js" in anime_html

    app = FastAPI()
    configs = ModelConfigs(tmp_path / "configs")
    app.include_router(motion_routes(MotionGeneration(configs)))
    client = TestClient(app)

    r_anime = client.get("/api/creation/motion/render-assets/anime.min.js")
    assert r_anime.status_code == 200
    assert len(r_anime.content) > 20_000

    r_lic = client.get("/api/creation/motion/render-assets/LICENSE")
    assert r_lic.status_code == 200
    assert "three.js authors" in r_lic.text
    assert "Julian Garnier" in r_lic.text


def test_real_chrome_anime_timeline_deterministic_seek_overrides_and_registered_list():
    if not find_chrome_binary():
        pytest.skip("Headless Chrome not installed")

    web = _sample_anime_web()
    assert _lint_motion_composition(web, 4.5) == []

    session = MotionInspectSession()
    try:
        fwd = inspect_web_motion_frames(web=web, duration=4.5, fps=30, times=[0.35, 1.05], include_image=True, chrome_session=session)
        rev = inspect_web_motion_frames(web=web, duration=4.5, fps=30, times=[4.10, 1.05], include_image=True, chrome_session=session)
        assert fwd["ok"] is True and rev["ok"] is True
        assert fwd.get("scriptErrors", []) == [] and rev.get("scriptErrors", []) == []

        im_f = _decode_jpeg_data_url(fwd["filmstripDataUrl"])
        im_r = _decode_jpeg_data_url(rev["filmstripDataUrl"])
        hw = im_f.width // 2
        motion_delta = _mean_abs_diff(im_f.crop((0, 0, hw, im_f.height)), im_f.crop((hw, 0, im_f.width, im_f.height)))
        assert motion_delta > 2.0, f"Expected visible Anime.js timeline motion, got diff={motion_delta:.3f}"

        seek_delta = _mean_abs_diff(im_f.crop((hw, 0, im_f.width, im_f.height)), im_r.crop((hw, 0, im_r.width, im_r.height)))
        assert seek_delta < 1.0, f"Out-of-order seek diverged (diff={seek_delta:.3f})"

        shifted = _sample_anime_web(overrides={"bento-clip": {"start": 1.30, "dx": 90, "dy": -40}})
        rep_shifted_early = inspect_web_motion_frames(web=shifted, duration=4.5, fps=30, times=[1.05], include_image=True, chrome_session=session)
        rep_shifted_active = inspect_web_motion_frames(web=shifted, duration=4.5, fps=30, times=[2.05], include_image=True, chrome_session=session)
        assert rep_shifted_early["ok"] is True and rep_shifted_active["ok"] is True
        assert rep_shifted_early.get("scriptErrors", []) == [] and rep_shifted_active.get("scriptErrors", []) == []
        shift_delta = _mean_abs_diff(
            _decode_jpeg_data_url(rep_shifted_early["filmstripDataUrl"]),
            _decode_jpeg_data_url(rep_shifted_active["filmstripDataUrl"]),
        )
        assert shift_delta > 2.0, f"Clip-bound timeline did not follow override start shift (diff={shift_delta:.3f})"

        reg_web = {
            "baseWidth": 1920,
            "baseHeight": 1080,
            "theme": {"background": "#0B1120", "accentColor": "#38BDF8", "textColor": "#FFFFFF"},
            "html": '<div class="pill-wrap" data-clip-id="pill" data-track="motion" data-start="0"><div class="pill-dot"></div></div>',
            "css": ".pill-wrap { position: absolute; left: 120px; top: 440px; width: 1200px; height: 200px; } .pill-dot { width: 140px; height: 140px; border-radius: 50%; background: var(--accent); }",
            "script": (
                'if (!window.__odDemoDot && ctx.anime) {\n'
                '  const dot = ctx.root.querySelector(".pill-dot");\n'
                '  window.__odDemoDot = ctx.anime.animate(dot, { translateX: [0, 900], duration: 2000, ease: "linear", autoplay: false });\n'
                '  window.__odAnime = [window.__odDemoDot];\n'
                '}\n'
            ),
            "overrides": {},
        }
        r_a = inspect_web_motion_frames(web=reg_web, duration=3.0, fps=30, times=[0.10, 1.50], include_image=True, chrome_session=session)
        r_b = inspect_web_motion_frames(web=reg_web, duration=3.0, fps=30, times=[2.80, 1.50], include_image=True, chrome_session=session)
        assert r_a["ok"] is True and r_b["ok"] is True
        assert r_a.get("scriptErrors", []) == [] and r_b.get("scriptErrors", []) == []
        ia, ib = _decode_jpeg_data_url(r_a["filmstripDataUrl"]), _decode_jpeg_data_url(r_b["filmstripDataUrl"])
        hw2 = ia.width // 2
        assert _mean_abs_diff(ia.crop((0, 0, hw2, ia.height)), ia.crop((hw2, 0, ia.width, ia.height))) > 0.5
        assert _mean_abs_diff(ia.crop((hw2, 0, ia.width, ia.height)), ib.crop((hw2, 0, ib.width, ib.height))) < 1.0
    finally:
        session.close()

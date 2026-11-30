from fractions import Fraction
import subprocess

import pytest

from capabilities import requires_ffmpeg
from opendirector.media.shot_detection import (
    _end_boundary,
    _fraction_text,
    _mean_intensity,
    _nearest_frame_pts,
    _normalize_pts,
    _normalized_stream_end,
    _pts_seconds,
    _rate_fraction,
    _representative_candidates,
    _select_representative,
    _shot_records,
    _vfr_summary,
    inspect_video_shots,
)


@requires_ffmpeg()
def test_representative_follows_display_rotation(tmp_path):
    pytest.importorskip("av")
    pytest.importorskip("scenedetect")
    from PIL import Image

    source = tmp_path / "landscape.mp4"
    rotated = tmp_path / "portrait.mp4"
    ffmpeg = ["ffmpeg", "-nostdin", "-v", "error"]
    subprocess.run([*ffmpeg, "-f", "lavfi", "-i",
                    "color=red:s=128x64:r=8:d=1,drawbox=x=64:y=0:w=64:h=64:color=blue:t=fill",
                    "-c:v", "libx264", "-threads", "1", str(source)], check=True)
    subprocess.run([*ffmpeg, "-display_rotation", "90", "-i", str(source),
                    "-c", "copy", str(rotated)], check=True)

    output = tmp_path / "breakdown"
    result = inspect_video_shots(rotated, output)
    shot, = result["shots"]
    with Image.open(output / shot["representative"]["path"]) as frame:
        assert frame.size == (64, 128)
        assert frame.getpixel((32, 32))[2] > 200
        assert frame.getpixel((32, 96))[0] > 200


def test_shot_records_use_real_pts_nonzero_origin_and_exclusive_ends():
    time_base = Fraction(1, 1000)
    original_pts = [5000, 5040, 5130, 5200, 5250]
    normalized = [_normalize_pts(pts, original_pts[0]) for pts in original_pts]
    assert normalized == [0, 40, 130, 200, 250]

    shots = _shot_records(
        normalized, time_base, [130], 300, "video-stream-duration"
    )

    assert [(shot["startPts"], shot["endPts"]) for shot in shots] == [
        (0, 130),
        (130, 300),
    ]
    assert shots[0]["endSeconds"] == pytest.approx(0.13)
    assert shots[1]["startSeconds"] == pytest.approx(0.13)
    assert shots[0]["endMethod"] == "next-cut"
    assert shots[-1]["endMethod"] == "video-stream-duration"
    assert shots[0]["representative"]["pts"] == 40
    assert shots[0]["representative"]["pts"] < shots[0]["endPts"]
    assert shots[0]["representative"]["seconds"] == pytest.approx(0.04)


def test_single_shot_spans_the_whole_bounded_input():
    shots = _shot_records(
        [0, 40, 80], Fraction(1, 1000), [], 120, "estimated-last-interval"
    )

    assert len(shots) == 1
    shot = shots[0]
    assert (shot["startPts"], shot["endPts"]) == (0, 120)
    assert shot["endMethod"] == "estimated-last-interval"
    assert shot["representative"]["pts"] == 40
    assert shot["representative"]["path"] == "frames/shot-0001.jpg"
    assert shot["timeBase"] == "1/1000"
    assert shot["description"] is None
    boundary = Fraction(shot["startPts"] + shot["endPts"], 2)
    assert abs(shot["representative"]["pts"] - boundary) == 20


def test_rapid_cuts_are_sorted_deduplicated_and_tail_cut_is_not_empty():
    time_base = Fraction(1, 1000)
    shots = _shot_records(
        [0, 10, 20, 30, 40],
        time_base,
        [30, 10, 30, 999, 0, 20],
        50,
        "video-stream-duration",
    )

    assert [(shot["startPts"], shot["endPts"]) for shot in shots] == [
        (0, 10),
        (10, 20),
        (20, 30),
        (30, 50),
    ]
    assert all(shot["endPts"] > shot["startPts"] for shot in shots)
    assert shots[-1]["startPts"] == 30
    assert shots[-1]["representative"]["pts"] == 40


def test_shot_times_only_come_from_pts_and_time_base_not_fps_ordinals():
    time_base = Fraction(1, 90000)
    shots = _shot_records(
        [0, 9000, 18000],
        time_base,
        [],
        27000,
        "video-stream-duration",
    )

    shot = shots[0]
    assert _pts_seconds(9000, time_base) == pytest.approx(0.1)
    assert shot["endSeconds"] == pytest.approx(0.3)
    assert shot["representative"]["pts"] == 9000
    assert shot["representative"]["seconds"] == pytest.approx(0.1)
    assert shot["representative"]["seconds"] != pytest.approx(300.0)


def test_vfr_summary_reports_irregular_observed_intervals():
    summary = _vfr_summary(
        [0, 33, 66, 133, 166], Fraction(1, 1000)
    )

    assert summary["intervalCount"] == 4
    assert summary["isVariable"] is True
    assert summary["minIntervalSeconds"] == pytest.approx(0.033)
    assert summary["maxIntervalSeconds"] == pytest.approx(0.067)
    assert summary["distinctIntervalCount"] == 2
    assert summary["observed"][0] == {"seconds": 0.033, "count": 3}


def test_regular_intervals_are_not_reported_as_vfr():
    summary = _vfr_summary([0, 40, 80, 120], Fraction(1, 1000))

    assert summary["intervalCount"] == 3
    assert summary["isVariable"] is False
    assert summary["minIntervalSeconds"] == pytest.approx(0.04)
    assert summary["maxIntervalSeconds"] == pytest.approx(0.04)


def test_end_boundary_prefers_real_frame_duration_then_video_stream_duration():
    time_base = Fraction(1, 1000)

    assert _end_boundary([0, 100, 200], time_base, 50, None) == (
        250,
        "last-frame-duration",
    )
    assert _end_boundary([0, 100, 200], time_base, None, 0.3) == (
        300,
        "video-stream-duration",
    )
    assert _end_boundary([0, 100, 200], time_base, None, 0.15) == (
        300,
        "estimated-last-interval",
    )
    assert _end_boundary([0], time_base, None, None) == (
        1,
        "estimated-timebase-tick",
    )


def test_rate_helpers_keep_rational_strings():
    assert _rate_fraction("30000/1001") == Fraction(30000, 1001)
    assert _rate_fraction("0/0") is None
    assert _fraction_text(Fraction(30000, 1001)) == "30000/1001"


def test_video_stream_end_accounts_for_first_decoded_pts_offset():
    stream = {"start_pts": 5000, "duration_ts": 300, "time_base": "1/1000"}
    assert _normalized_stream_end(stream, 5040, Fraction(1, 1000)) == pytest.approx(.26)
    assert _normalized_stream_end({"start_time": "5", "duration": "0.3"},
        5040, Fraction(1, 1000)) == pytest.approx(.26)
    assert _normalized_stream_end({"duration": "20"}, 5040, Fraction(1, 1000)) is None


def test_adaptive_detector_does_not_fabricate_cuts_from_incomplete_tail_window():
    pytest.importorskip("scenedetect")
    numpy = pytest.importorskip("numpy")
    from scenedetect import AdaptiveDetector, FrameTimecode
    from scenedetect.common import Timecode

    fps = 30
    time_base = Fraction(1, fps)
    black = numpy.zeros((36, 64, 3), dtype=numpy.uint8)
    white = numpy.full((36, 64, 3), 255, dtype=numpy.uint8)
    frames = [black] * 6 + [white] * 4 + [black] * 2
    detector = AdaptiveDetector(
        adaptive_threshold=3.0, min_scene_len=0.1, min_content_val=15.0
    )

    cuts = []
    for index, image in enumerate(frames):
        timecode = FrameTimecode(Timecode(index, time_base), Fraction(fps, 1))
        cuts.extend(detector.process_frame(timecode, image))

    cut_pts = [int(timecode.pts) for timecode in cuts]
    assert cut_pts, "expected a cut from the complete adaptive window"
    assert all(pts < 10 for pts in cut_pts), (
        "the incomplete adaptive window tail must not invent cuts"
    )

    shots = _shot_records(
        list(range(len(frames))),
        time_base,
        cut_pts,
        len(frames),
        "video-stream-duration",
    )
    assert shots[-1]["endPts"] == len(frames)
    assert all(shot["endPts"] > shot["startPts"] for shot in shots)


def test_nearest_frame_pts_matches_bruteforce_for_ranges_ties_and_fractions():
    frame_pts = [0, 40, 130, 200, 250]

    def bruteforce(target, start, end):
        best = None
        for pts in frame_pts:
            if pts < start or pts >= end:
                continue
            key = (abs(Fraction(int(pts)) - target), int(pts))
            if best is None or key < best[0]:
                best = (key, int(pts))
        return best[1] if best is not None else None

    cases = [
        (Fraction(65), 0, 200),
        (Fraction(85), 0, 200),
        (Fraction(85, 2), 40, 130),
        (Fraction(-1000), 0, 130),
        (Fraction(1000), 0, 130),
        (Fraction(129), 40, 130),
        (Fraction(130), 40, 130),
        (Fraction(0), 130, 250),
        (Fraction(200), 0, 200),
        (Fraction(999), 0, 0),
        (Fraction(999), 10, 10),
    ]

    for target, start, end in cases:
        assert _nearest_frame_pts(frame_pts, target, start, end) == bruteforce(
            target, start, end
        )
    assert _nearest_frame_pts([], Fraction(0), 0, 10) is None


def test_save_representatives_stops_after_last_candidate_and_detects_missing(
    monkeypatch, tmp_path
):
    from opendirector.media import shot_detection

    time_base = Fraction(1, 1000)
    shots = [
        {
            "startPts": 0,
            "endPts": 1000,
            "representative": {
                "path": "frames/shot-0001.jpg",
                "selection": {"sampledFrames": [{"pts": 100}, {"pts": 200}]},
            },
        },
        {
            "startPts": 1000,
            "endPts": 2000,
            "representative": {
                "path": "frames/shot-0002.jpg",
                "selection": {"sampledFrames": [{"pts": 1100}, {"pts": 1200}]},
            },
        },
    ]

    class FakeFrame:
        rotation = 0

        def __init__(self, pts):
            self.pts = pts

        def to_image(self):
            return object()

    class FakeContainer:
        def __init__(self, frame_pts, decoded):
            self._frame_pts = frame_pts
            self._decoded = decoded

        def decode(self, stream):
            for pts in self._frame_pts:
                self._decoded.append(pts)
                yield FakeFrame(pts)

        def close(self):
            pass

    frames_to_decode = [list(range(0, 2001))]

    def fake_open_video(path):
        container = FakeContainer(frames_to_decode[0], decoded)
        return container, object(), time_base

    saved = []
    decoded = []
    monkeypatch.setattr(shot_detection, "_open_video", fake_open_video)
    monkeypatch.setattr(
        shot_detection, "_mean_intensity", lambda image: 128.0
    )
    monkeypatch.setattr(
        shot_detection,
        "_save_thumbnail",
        lambda image, target, max_width: saved.append(target.name),
    )

    shot_detection._save_representatives(
        tmp_path / "video.mp4", 0, time_base, shots, tmp_path, 640, 12.0
    )

    assert decoded == list(range(0, 1201))
    assert saved == ["shot-0001.jpg", "shot-0002.jpg"]
    assert shots[-1]["representative"]["pts"] == 1200

    frames_to_decode[0] = [pts for pts in range(0, 2001) if pts != 1200]
    missing_shots = [
        {
            **shot,
            "representative": {
                **shot["representative"],
                "selection": {
                    "sampledFrames": [
                        dict(sample)
                        for sample in shot["representative"]["selection"][
                            "sampledFrames"
                        ]
                    ]
                },
            },
        }
        for shot in shots
    ]
    for shot in missing_shots:
        for sample in shot["representative"]["selection"]["sampledFrames"]:
            sample.pop("meanIntensity", None)
    with pytest.raises(RuntimeError, match="1200"):
        shot_detection._save_representatives(
            tmp_path / "video.mp4",
            0,
            time_base,
            missing_shots,
            tmp_path,
            640,
            12.0,
        )


def test_representative_candidates_stay_inside_shot_and_exclude_end():
    frame_pts = [0, 40, 60, 100, 200]

    candidates = _representative_candidates(frame_pts, 0, 100)

    assert candidates == [40, 60]
    assert all(0 <= pts < 100 for pts in candidates)
    assert 100 not in candidates


def test_representative_candidates_deduplicate_single_frame_shot():
    assert _representative_candidates([0], 0, 10) == [0]
    assert _representative_candidates([], 0, 10) == []


def test_representative_selection_prefers_visible_over_black_midpoint():
    samples = [
        {"pts": 50, "meanIntensity": 160.0},
        {"pts": 100, "meanIntensity": 0.0},
        {"pts": 150, "meanIntensity": 120.0},
    ]

    selected = _select_representative(samples, 0, 200, 12.0)

    assert selected == {"pts": 50, "visibility": "visible"}


def test_representative_selection_keeps_midpoint_when_all_samples_are_dark():
    samples = [
        {"pts": 50, "meanIntensity": 0.0},
        {"pts": 100, "meanIntensity": 3.0},
        {"pts": 150, "meanIntensity": 1.0},
    ]

    selected = _select_representative(samples, 0, 200, 12.0)

    assert selected == {"pts": 100, "visibility": "low_visibility"}


def test_representative_selection_uses_earlier_pts_on_midpoint_tie():
    samples = [
        {"pts": 60, "meanIntensity": 80.0},
        {"pts": 40, "meanIntensity": 80.0},
    ]

    selected = _select_representative(samples, 0, 100, 12.0)

    assert selected["pts"] == 40


def test_representative_candidates_use_normalized_pts_for_nonzero_origin():
    original_pts = [9000, 9040, 9100, 9200]
    normalized = [_normalize_pts(pts, original_pts[0]) for pts in original_pts]
    assert normalized == [0, 40, 100, 200]

    candidates = _representative_candidates(normalized, 0, 100)

    assert candidates == [40]


def test_shot_records_sample_candidates_in_representative_time_base():
    time_base = Fraction(1, 1000)

    shots = _shot_records(
        [0, 100, 200, 300], time_base, [], 400, "video-stream-duration"
    )

    representative = shots[0]["representative"]
    assert representative["selection"]["method"] == "visible-near-midpoint"
    assert representative["selection"]["intensityThreshold"] == 12.0
    samples = representative["selection"]["sampledFrames"]
    assert [sample["pts"] for sample in samples] == [100, 200, 300]
    assert all(
        sample["seconds"] == pytest.approx(sample["pts"] / 1000)
        for sample in samples
    )


def test_mean_intensity_measures_downscaled_rgb_pixels():
    image_module = pytest.importorskip("PIL.Image")
    image = image_module.new("RGB", (200, 100), (10, 20, 30))

    assert _mean_intensity(image) == pytest.approx(20.0)

    split = image_module.new("RGB", (200, 100), (0, 0, 0))
    draw = pytest.importorskip("PIL.ImageDraw").Draw(split)
    draw.rectangle((100, 0, 199, 99), fill=(255, 255, 255))

    assert _mean_intensity(split) == pytest.approx(127.5, abs=2.0)

"""Bounded shot analysis for reference videos.

This internal analysis slice decodes a bounded source with PyAV, feeds real frame
timestamps to PySceneDetect's AdaptiveDetector, and writes representative JPEGs.
It does not call a VLM, create descriptions, or persist project objects.
"""

from bisect import bisect_left
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import subprocess
import time

from opendirector.media.probe import probe_file, require_ffprobe

SCHEMA_VERSION = 1
DEFAULT_MAX_DURATION_SECONDS = 120.0
DEFAULT_REPRESENTATIVE_INTENSITY_THRESHOLD = 12.0
_JPEG_QUALITY = 85
_REPRESENTATIVE_CANDIDATE_LIMIT = 3
_REPRESENTATIVE_SAMPLE_WIDTH = 64
_FFPROBE_STREAM_FIELDS = (
    "index,codec_name,width,height,time_base,avg_frame_rate,r_frame_rate,"
    "duration,duration_ts,start_time,start_pts,nb_frames"
)


def inspect_video_shots(
    path,
    output_directory,
    adaptive_threshold=3.0,
    min_scene_seconds=0.1,
    min_content_val=15.0,
    max_width=640,
    representative_intensity_threshold=DEFAULT_REPRESENTATIVE_INTENSITY_THRESHOLD,
    *,
    max_duration_seconds=DEFAULT_MAX_DURATION_SECONDS,
):
    """Decode a bounded video and return a concise shot analysis record.

    Representative frames are written below ``output_directory/frames``. All PTS
    values in shots are normalized to the first decoded frame and expressed in
    ``source.timeBase`` units. ``source.originPts`` and ``lastFramePts`` retain
    native stream PTS. Seconds never come from a frame ordinal divided by FPS.

    Brightness of up to three sampled frames is a heuristic, not a semantic
    quality score. Dark footage remains valid and can be marked low_visibility.
    """
    source_path = Path(path)
    output_path = Path(output_directory)
    if not source_path.is_file():
        raise ValueError(f"Video does not exist: {source_path}")
    if not math.isfinite(adaptive_threshold) or adaptive_threshold <= 0:
        raise ValueError("adaptive_threshold must be a positive finite number")
    if not math.isfinite(min_scene_seconds) or min_scene_seconds < 0:
        raise ValueError("min_scene_seconds must be a non-negative finite number")
    if not math.isfinite(min_content_val) or min_content_val < 0:
        raise ValueError("min_content_val must be a non-negative finite number")
    if not isinstance(max_width, int) or max_width < 1:
        raise ValueError("max_width must be a positive integer")
    if not math.isfinite(representative_intensity_threshold) or not (
        0 <= representative_intensity_threshold <= 255
    ):
        raise ValueError(
            "representative_intensity_threshold must be a finite number "
            "between 0 and 255"
        )
    if not math.isfinite(max_duration_seconds) or max_duration_seconds <= 0:
        raise ValueError("max_duration_seconds must be a positive finite number")

    output_path.mkdir(parents=True, exist_ok=True)
    (output_path / "frames").mkdir(parents=True, exist_ok=True)

    probe_started = time.perf_counter()
    try:
        probe_info = probe_file(
            source_path, "video", include_container=True, include_codecs=True
        )
    except Exception as exc:
        raise RuntimeError(f"Could not probe video {source_path.name}") from exc
    stream_info = _ffprobe_video_stream(source_path)
    stream_duration = _positive_float(stream_info.get("duration"))
    if stream_duration is not None and stream_duration > max_duration_seconds:
        raise ValueError(
            f"Video is {stream_duration:.3f}s, above the {max_duration_seconds:.3f}s limit"
        )
    if stream_duration is None:
        probe_duration = _positive_float(probe_info.get("durationSeconds"))
        if probe_duration is not None and probe_duration > max_duration_seconds:
            raise ValueError(
                f"Video is {probe_duration:.3f}s, above the {max_duration_seconds:.3f}s limit"
            )
    probe_seconds = time.perf_counter() - probe_started

    hash_started = time.perf_counter()
    digest = _sha256(source_path)
    hash_seconds = time.perf_counter() - hash_started

    detection_started = time.perf_counter()
    detection = _detect_cuts(
        source_path,
        probe_info,
        stream_info,
        adaptive_threshold=adaptive_threshold,
        min_scene_seconds=min_scene_seconds,
        min_content_val=min_content_val,
        max_width=max_width,
        max_duration_seconds=max_duration_seconds,
    )
    detection_seconds = time.perf_counter() - detection_started

    time_base = detection["time_base"]
    frame_pts = detection["frame_pts"]
    shots = _shot_records(
        frame_pts,
        time_base,
        detection["cut_pts"],
        detection["end_pts"],
        detection["end_method"],
        representative_intensity_threshold,
    )

    thumbnail_started = time.perf_counter()
    _save_representatives(
        source_path,
        detection["origin_pts"],
        time_base,
        shots,
        output_path,
        max_width,
        representative_intensity_threshold,
    )
    thumbnail_seconds = time.perf_counter() - thumbnail_started

    avg_rate = _rate_fraction(stream_info.get("avg_frame_rate")) or _rate_fraction(
        probe_info.get("frameRate")
    )
    r_rate = _rate_fraction(stream_info.get("r_frame_rate"))
    origin_pts = detection["origin_pts"]

    return {
        "schemaVersion": SCHEMA_VERSION,
        "source": {
            "filename": source_path.name,
            "sha256": digest,
            "width": int(probe_info["width"]),
            "height": int(probe_info["height"]),
            "durationSeconds": _round_seconds(_pts_seconds(detection["end_pts"], time_base)),
            "avgFrameRate": _fraction_text(avg_rate),
            "rFrameRate": _fraction_text(r_rate),
            "timeBase": _fraction_text(time_base),
            "originPts": int(origin_pts),
            "lastFramePts": int(origin_pts) + frame_pts[-1],
            "decodedFrameCount": len(frame_pts),
            "ptsSemantics": (
                "Shot and representative PTS values are original stream PTS minus "
                "originPts; seconds are PTS * timeBase."
            ),
            "videoStreamDurationSeconds": _round_seconds(stream_duration)
            if stream_duration is not None
            else None,
            "vfr": _vfr_summary(frame_pts, time_base),
        },
        "detector": {
            "name": "AdaptiveDetector",
            "version": detection["version"],
            "parameters": {
                "adaptiveThreshold": adaptive_threshold,
                "minSceneSeconds": min_scene_seconds,
                "minContentVal": min_content_val,
                "windowWidth": 2,
                "maxWidth": max_width,
                "maxDurationSeconds": max_duration_seconds,
                "representativeIntensityThreshold": float(
                    representative_intensity_threshold
                ),
            },
        },
        "shots": shots,
        "timings": {
            "probeSeconds": _round_seconds(probe_seconds),
            "hashSeconds": _round_seconds(hash_seconds),
            "detectionSeconds": _round_seconds(detection_seconds),
            "thumbnailSeconds": _round_seconds(thumbnail_seconds),
        },
    }


def _detect_cuts(
    path,
    probe_info,
    stream_info,
    *,
    adaptive_threshold,
    min_scene_seconds,
    min_content_val,
    max_width,
    max_duration_seconds,
):
    try:
        import scenedetect
        from scenedetect import AdaptiveDetector, FrameTimecode
        from scenedetect.common import Timecode
        from av.video.reformatter import VideoReformatter
    except ImportError as exc:
        raise RuntimeError(
            "Shot analysis requires PySceneDetect 0.7.1 and PyAV"
        ) from exc

    rate = _detector_rate(probe_info, stream_info)
    container, stream, time_base = _open_video(path)
    detector = AdaptiveDetector(
        adaptive_threshold=adaptive_threshold,
        min_scene_len=min_scene_seconds,
        min_content_val=min_content_val,
    )
    frame_pts = []
    cuts = []
    origin_pts = None
    last_frame_duration = None
    resize = VideoReformatter()
    to_bgr = VideoReformatter()
    try:
        for frame in container.decode(stream):
            if frame.pts is None:
                raise RuntimeError("Decoded video frame has no presentation timestamp")
            if frame.time_base != time_base:
                raise RuntimeError("Decoded frame and stream time bases differ")
            original_pts = int(frame.pts)
            if origin_pts is None:
                origin_pts = original_pts
            normalized_pts = _normalize_pts(original_pts, origin_pts)
            if frame_pts and normalized_pts <= frame_pts[-1]:
                raise RuntimeError("Video frame PTS values are not strictly increasing")
            if _pts_seconds(normalized_pts, time_base) > max_duration_seconds:
                raise ValueError(
                    f"Video exceeds the {max_duration_seconds:.3f}s analysis limit"
                )
            frame_pts.append(normalized_pts)
            frame_duration = getattr(frame, "duration", None)
            last_frame_duration = (
                int(frame_duration)
                if frame_duration is not None and int(frame_duration) > 0
                else None
            )
            timecode = FrameTimecode(Timecode(normalized_pts, time_base), rate)
            picture = frame
            if frame.width > max_width:
                picture = resize.reformat(frame, width=max_width,
                    height=max(1, round(frame.height * max_width / frame.width)))
            cuts.extend(
                detector.process_frame(
                    timecode, to_bgr.reformat(picture, format="bgr24").to_ndarray()
                )
            )
    finally:
        container.close()

    if origin_pts is None or not frame_pts:
        raise ValueError("Video contains no decodable frames")

    last_timecode = FrameTimecode(Timecode(frame_pts[-1], time_base), rate)
    cuts.extend(detector.post_process(last_timecode))
    cut_pts = sorted({int(timecode.pts) for timecode in cuts})

    end_pts, end_method = _end_boundary(
        frame_pts,
        time_base,
        last_frame_duration,
        _normalized_stream_end(stream_info, origin_pts, time_base),
    )
    return {
        "version": str(getattr(scenedetect, "__version__", "unknown")),
        "time_base": time_base,
        "origin_pts": origin_pts,
        "frame_pts": frame_pts,
        "cut_pts": cut_pts,
        "end_pts": end_pts,
        "end_method": end_method,
    }


def _save_representatives(
    path,
    origin_pts,
    time_base,
    shots,
    output_path,
    max_width,
    representative_intensity_threshold,
):
    candidate_owner = {}
    for shot_index, shot in enumerate(shots):
        for sample in shot["representative"]["selection"]["sampledFrames"]:
            pts = int(sample["pts"])
            if pts in candidate_owner:
                raise RuntimeError(
                    "Representative candidate frames are not unique across shots"
                )
            candidate_owner[pts] = shot_index

    selected = {}
    current_index = None
    requested_candidates = len(candidate_owner)
    seen_candidates = 0

    def finalize(shot_index):
        record = selected[shot_index]
        shot = shots[shot_index]
        target = output_path / shot["representative"]["path"]
        image = record["image"]
        if record["rotation"]:
            image = image.rotate(record["rotation"], expand=True)
        _save_thumbnail(image, target, max_width)
        shot["representative"]["pts"] = int(record["pts"])
        shot["representative"]["timeBase"] = _fraction_text(time_base)
        shot["representative"]["seconds"] = _round_seconds(
            _pts_seconds(record["pts"], time_base)
        )
        shot["representative"]["visibility"] = record["visibility"]
        del selected[shot_index]

    container, stream, second_time_base = _open_video(path)
    if second_time_base != time_base:
        container.close()
        raise RuntimeError("Video time base changed between analysis passes")
    try:
        for frame in container.decode(stream):
            if frame.pts is None:
                raise RuntimeError("Decoded video frame has no presentation timestamp")
            normalized_pts = _normalize_pts(int(frame.pts), origin_pts)
            shot_index = candidate_owner.get(normalized_pts)
            if shot_index is None:
                continue
            seen_candidates += 1
            if current_index is not None and shot_index != current_index:
                finalize(current_index)
                current_index = None
            shot = shots[shot_index]
            sample = next(
                candidate
                for candidate in shot["representative"]["selection"]["sampledFrames"]
                if int(candidate["pts"]) == normalized_pts
            )
            image = frame.to_image()
            mean_intensity = _mean_intensity(image)
            sample["meanIntensity"] = round(float(mean_intensity), 3)
            candidate = {
                "pts": normalized_pts,
                "meanIntensity": mean_intensity,
                "visibility": (
                    "visible"
                    if mean_intensity >= representative_intensity_threshold
                    else "low_visibility"
                ),
                "image": image,
                "rotation": frame.rotation,
            }
            midpoint = _midpoint_pts(shot["startPts"], shot["endPts"])
            if _prefer_candidate(
                candidate,
                selected.get(shot_index),
                representative_intensity_threshold,
                midpoint,
            ):
                selected[shot_index] = candidate
            current_index = shot_index
            if seen_candidates >= requested_candidates:
                break
        if current_index is not None:
            finalize(current_index)
    finally:
        container.close()

    missing = [
        int(sample["pts"])
        for shot in shots
        for sample in shot["representative"]["selection"]["sampledFrames"]
        if "meanIntensity" not in sample
    ]
    if missing:
        raise RuntimeError(
            "Representative frames were not found during the second decode: "
            + ", ".join(str(value) for value in sorted(missing))
        )


def _mean_intensity(image, max_sample_width=_REPRESENTATIVE_SAMPLE_WIDTH):
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Shot analysis requires Pillow") from exc

    sample = image.convert("RGB")
    if sample.width > max_sample_width:
        height = max(1, round(sample.height * max_sample_width / sample.width))
        sample = sample.resize(
            (max_sample_width, height), Image.Resampling.BILINEAR
        )
    data = sample.tobytes()
    if not data:
        return 0.0
    return sum(data) / len(data)


def _save_thumbnail(image, target, max_width):
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Shot analysis requires Pillow") from exc

    if image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, height), Image.Resampling.LANCZOS)
    image.convert("RGB").save(target, "JPEG", quality=_JPEG_QUALITY)


def _open_video(path):
    try:
        import av
    except ImportError as exc:
        raise RuntimeError("Shot analysis requires PyAV") from exc
    try:
        container = av.open(str(path))
    except Exception as exc:
        raise RuntimeError(f"PyAV could not open video {path.name}") from exc
    try:
        if not container.streams.video:
            raise RuntimeError(f"Video {path.name} has no video stream")
        stream = container.streams.video[0]
        time_base = _time_base(stream.time_base)
    except BaseException:
        container.close()
        raise
    return container, stream, time_base


def _time_base(value):
    try:
        result = Fraction(value)
    except (TypeError, ValueError, ZeroDivisionError) as exc:
        raise RuntimeError("Video stream has no valid rational time base") from exc
    if result <= 0:
        raise RuntimeError("Video stream time base must be positive")
    return result


def _detector_rate(probe_info, stream_info):
    rate = (
        _rate_fraction(stream_info.get("avg_frame_rate"))
        or _rate_fraction(stream_info.get("r_frame_rate"))
        or _rate_fraction(probe_info.get("frameRate"))
    )
    if rate is None:
        raise RuntimeError("Video stream has no valid frame rate")
    return rate


def _ffprobe_video_stream(path):
    try:
        require_ffprobe()
    except Exception as exc:
        raise RuntimeError("ffprobe is required for shot analysis") from exc
    try:
        process = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-select_streams",
                "v:0",
                "-show_entries",
                f"stream={_FFPROBE_STREAM_FIELDS}",
                "-of",
                "json",
                str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"ffprobe failed for {path.name}") from exc
    if len(process.stdout) > 1024 * 1024:
        raise RuntimeError("ffprobe video stream metadata is unexpectedly large")
    try:
        value = json.loads(process.stdout)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"ffprobe returned invalid JSON for {path.name}") from exc
    streams = value.get("streams") or []
    if not streams:
        raise RuntimeError(f"Video {path.name} has no video stream")
    return streams[0]


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while True:
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_pts(original_pts, origin_pts):
    return int(original_pts) - int(origin_pts)


def _pts_seconds(pts, time_base):
    return float(Fraction(pts) * time_base)


def _vfr_summary(frame_pts, time_base):
    intervals = [
        float(Fraction(later - earlier) * time_base)
        for earlier, later in zip(frame_pts, frame_pts[1:])
        if later > earlier
    ]
    if not intervals:
        return {
            "intervalCount": 0,
            "isVariable": False,
            "minIntervalSeconds": None,
            "maxIntervalSeconds": None,
            "meanIntervalSeconds": None,
            "distinctIntervalCount": 0,
            "observed": [],
        }

    counts = {}
    for value in intervals:
        key = round(value, 6)
        counts[key] = counts.get(key, 0) + 1
    observed = [
        {"seconds": seconds, "count": count}
        for seconds, count in sorted(
            counts.items(), key=lambda item: (-item[1], item[0])
        )[:8]
    ]
    minimum = min(intervals)
    maximum = max(intervals)
    mean = sum(intervals) / len(intervals)
    tolerance = max(1e-6, mean * 0.001)
    return {
        "intervalCount": len(intervals),
        "isVariable": (maximum - minimum) > tolerance,
        "minIntervalSeconds": round(minimum, 6),
        "maxIntervalSeconds": round(maximum, 6),
        "meanIntervalSeconds": round(mean, 6),
        "distinctIntervalCount": len(counts),
        "observed": observed,
    }


def _end_boundary(frame_pts, time_base, last_frame_duration, stream_duration):
    last_pts = frame_pts[-1]
    if isinstance(last_frame_duration, int) and last_frame_duration > 0:
        return last_pts + last_frame_duration, "last-frame-duration"
    if stream_duration is not None:
        end_pts = round(Fraction(str(stream_duration)) / time_base)
        if end_pts > last_pts:
            return int(end_pts), "video-stream-duration"
    if len(frame_pts) > 1:
        interval = frame_pts[-1] - frame_pts[-2]
        if interval > 0:
            return last_pts + interval, "estimated-last-interval"
    return last_pts + 1, "estimated-timebase-tick"


def _normalized_stream_end(stream_info, origin_pts, time_base):
    """Locate the stream end relative to the first frame, never the audio end."""
    try:
        stream_base = _time_base(stream_info["time_base"])
        end = (int(stream_info["start_pts"]) + int(stream_info["duration_ts"])) * stream_base
    except (KeyError, TypeError, ValueError, RuntimeError):
        duration = _positive_float(stream_info.get("duration"))
        if duration is None:
            return None
        try:
            start = Fraction(str(stream_info["start_time"]))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            return None
        end = start + Fraction(str(duration))
    relative_end = end - origin_pts * time_base
    return float(relative_end) if relative_end > 0 else None


def _midpoint_pts(start_pts, end_pts):
    return Fraction(int(start_pts) + int(end_pts), 2)


def _nearest_frame_pts(frame_pts, target_pts, start_pts, end_pts):
    """Return the frame nearest ``target_pts`` within ``[start_pts, end_pts)``.

    ``frame_pts`` is the strictly increasing decoded PTS sequence produced by
    ``_detect_cuts``. Binary search avoids rescanning every frame for each
    representative candidate.
    """
    if not frame_pts or end_pts <= start_pts:
        return None
    first = bisect_left(frame_pts, start_pts)
    stop = bisect_left(frame_pts, end_pts)
    if first >= stop:
        return None
    insertion = bisect_left(frame_pts, target_pts, first, stop)
    best_key = None
    best_pts = None
    if insertion > first:
        pts = int(frame_pts[insertion - 1])
        best_key = (abs(Fraction(pts) - target_pts), pts)
        best_pts = pts
    if insertion < stop:
        pts = int(frame_pts[insertion])
        key = (abs(Fraction(pts) - target_pts), pts)
        if best_key is None or key < best_key:
            best_key = key
            best_pts = pts
    return best_pts


def _representative_pts(frame_pts, start_pts, end_pts):
    return _nearest_frame_pts(
        frame_pts, _midpoint_pts(start_pts, end_pts), start_pts, end_pts
    )


def _representative_candidates(
    frame_pts,
    start_pts,
    end_pts,
    limit=_REPRESENTATIVE_CANDIDATE_LIMIT,
):
    start = int(start_pts)
    end = int(end_pts)
    if end <= start:
        return []
    span = end - start
    candidates = []
    seen = set()
    for numerator in (1, 2, 3):
        target = Fraction(start, 1) + Fraction(span * numerator, 4)
        pts = _nearest_frame_pts(frame_pts, target, start, end)
        if pts is None or pts in seen:
            continue
        seen.add(pts)
        candidates.append(pts)
        if len(candidates) >= limit:
            break
    return candidates


def _representative_sort_key(pts, midpoint):
    return (abs(Fraction(int(pts)) - midpoint), int(pts))


def _prefer_candidate(candidate, current, threshold, midpoint):
    if current is None:
        return True
    candidate_visible = candidate["meanIntensity"] >= threshold
    current_visible = current["meanIntensity"] >= threshold
    if candidate_visible != current_visible:
        return candidate_visible
    return _representative_sort_key(
        candidate["pts"], midpoint
    ) < _representative_sort_key(current["pts"], midpoint)


def _select_representative(samples, start_pts, end_pts, threshold):
    if not samples:
        raise ValueError("Cannot select a representative without sampled frames")
    midpoint = _midpoint_pts(start_pts, end_pts)
    chosen = None
    for sample in samples:
        candidate = {
            "pts": int(sample["pts"]),
            "meanIntensity": float(sample["meanIntensity"]),
        }
        if _prefer_candidate(candidate, chosen, threshold, midpoint):
            chosen = candidate
    return {
        "pts": chosen["pts"],
        "visibility": (
            "visible"
            if chosen["meanIntensity"] >= threshold
            else "low_visibility"
        ),
    }


def _shot_records(
    frame_pts,
    time_base,
    cut_pts,
    end_pts,
    end_method,
    representative_intensity_threshold=DEFAULT_REPRESENTATIVE_INTENSITY_THRESHOLD,
):
    if not frame_pts:
        raise ValueError("Cannot build shots without decoded frames")
    if end_pts <= frame_pts[-1]:
        raise ValueError("Shot end must be after the last decoded frame")

    frame_set = set(frame_pts)
    starts = [frame_pts[0]]
    for pts in sorted({int(value) for value in cut_pts}):
        if pts in frame_set and pts > starts[-1]:
            starts.append(pts)
    bounds = starts + [int(end_pts)]
    time_base_text = _fraction_text(time_base)

    shots = []
    for index, (start_pts, stop_pts) in enumerate(zip(bounds, bounds[1:]), 1):
        if stop_pts <= start_pts:
            continue
        candidates = _representative_candidates(frame_pts, start_pts, stop_pts)
        if not candidates:
            raise RuntimeError(f"Shot {index} contains no decoded frame")
        midpoint = _midpoint_pts(start_pts, stop_pts)
        representative_pts = _representative_pts(frame_pts, start_pts, stop_pts)
        if representative_pts not in candidates:
            representative_pts = min(
                candidates,
                key=lambda pts: _representative_sort_key(pts, midpoint),
            )
        is_last = index == len(bounds) - 1
        shots.append(
            {
                "id": f"shot-{index:04d}",
                "startSeconds": _round_seconds(_pts_seconds(start_pts, time_base)),
                "endSeconds": _round_seconds(_pts_seconds(stop_pts, time_base)),
                "startPts": int(start_pts),
                "endPts": int(stop_pts),
                "timeBase": time_base_text,
                "representative": {
                    "path": f"frames/shot-{index:04d}.jpg",
                    "pts": int(representative_pts),
                    "timeBase": time_base_text,
                    "seconds": _round_seconds(
                        _pts_seconds(representative_pts, time_base)
                    ),
                    "selection": {
                        "method": "visible-near-midpoint",
                        "scope": "sampled_frames",
                        "intensityThreshold": float(
                            representative_intensity_threshold
                        ),
                        "sampledFrames": [
                            {
                                "pts": int(pts),
                                "seconds": _round_seconds(
                                    _pts_seconds(pts, time_base)
                                ),
                            }
                            for pts in candidates
                        ],
                    },
                },
                "endMethod": end_method if is_last else "next-cut",
                "description": None,
            }
        )
    return shots


def _rate_fraction(value):
    if value is None:
        return None
    if isinstance(value, Fraction):
        return value if value > 0 else None
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or value <= 0:
            return None
        return Fraction(value).limit_denominator(1001)
    text = str(value).strip()
    if not text or text.lower() in {"n/a", "unknown", "0/0"}:
        return None
    try:
        if "/" in text:
            numerator, denominator = text.split("/", 1)
            result = Fraction(int(numerator), int(denominator))
        else:
            number = float(text)
            if not math.isfinite(number) or number <= 0:
                return None
            result = Fraction(number).limit_denominator(1001)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    return result if result > 0 else None


def _fraction_text(value):
    if value is None:
        return None
    return f"{value.numerator}/{value.denominator}"


def _positive_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _round_seconds(value):
    if value is None:
        return None
    return round(float(value), 6)

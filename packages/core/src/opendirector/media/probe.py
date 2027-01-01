"""Probe uploaded/generated media using a bounded local ffprobe process."""

from fractions import Fraction
import json
import math
import os
import signal
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import Event
import time

from opendirector.domain.projects import ProjectError


def require_ffprobe():
    if not shutil.which("ffprobe"):
        raise ProjectError("视频和音频需要 FFmpeg：请安装并确保 ffprobe 在 PATH 中，然后重启服务。", 409)


def probe(data: bytes, suffix: str, kind: str, *, include_codecs=False, include_container=False):
    require_ffprobe()
    with tempfile.TemporaryDirectory(prefix="opendirector-probe-") as folder:
        file = Path(folder) / ("input" + suffix)
        file.write_bytes(data)
        return probe_file(file, kind, include_codecs=include_codecs, include_container=include_container)


def media_output(args, *, cancel: Event | None, stderr=subprocess.DEVNULL):
    if cancel is None:
        return subprocess.check_output(args, stderr=stderr, timeout=15)
    if cancel.is_set():
        raise InterruptedError('media_cancelled')
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=stderr, start_new_session=os.name == "posix") as process:
        deadline = time.monotonic() + 15
        try:
            while not cancel.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(args, 15)
                try:
                    output, _ = process.communicate(timeout=min(remaining, 0.1))
                except subprocess.TimeoutExpired:
                    continue
                if process.returncode:
                    raise subprocess.CalledProcessError(process.returncode, args)
                return output
            raise InterruptedError('media_cancelled')
        finally:
            if process.returncode is None:
                try:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except ProcessLookupError:
                    pass


def _packet_duration(file: Path, cancel) -> float:
    """Derive duration from demuxed packet timestamps.

    MediaRecorder WebM is written as a live stream and often has no duration in
    its container or stream headers. The packets still carry timestamps, so use
    the last packet end as a bounded fallback instead of rejecting valid media.
    """
    report = media_output(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-show_entries", "packet=pts_time,duration_time", "-of", "csv=p=0", str(file)],
        cancel=cancel)
    if len(report) > 8 * 1024 * 1024:
        raise ValueError()
    end = last = None
    for line in report.decode("utf-8", "replace").splitlines():
        values = line.split(",")
        try:
            pts = float(values[0])
        except (ValueError, IndexError):
            continue
        if not math.isfinite(pts):
            continue
        last = pts if last is None else max(last, pts)
        try:
            packet_end = pts + float(values[1])
        except (ValueError, IndexError):
            continue
        if math.isfinite(packet_end):
            end = packet_end if end is None else max(end, packet_end)
    if end is not None and end > 0:
        return end
    # A final packet without a duration still has a useful presentation time.
    return last + 0.001 if last is not None else 0


def probe_file(file: Path, kind: str, *, include_container=False, include_codecs=False, verify_packets=False,
               cancel: Event | None = None):
    """Inspect an existing staged file without copying it into memory."""
    require_ffprobe()
    try:
        options = ["-count_packets"] if verify_packets else []
        report = media_output(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", *options,
            "-show_streams", "-show_format", "-of", "json", str(file)], cancel=cancel,
            stderr=subprocess.STDOUT if verify_packets else subprocess.DEVNULL)
        if len(report) > 1024 * 1024:
            raise ValueError()
        value = json.loads(report)
        stream = next(item for item in value["streams"] if item["codec_type"] == kind)
        if verify_packets:
            packets = int(stream.get("nb_read_packets", 0))
            if packets <= 0 or packets < int(stream.get("nb_frames", 0)):
                raise ValueError()
        duration = float(value.get("format", {}).get("duration") or stream.get("duration") or 0)
        if not math.isfinite(duration) or duration <= 0:
            duration = _packet_duration(file, cancel)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError()
        common = {"kind": kind, "durationMs": round(duration * 1000)}
        if include_codecs:
            common.update(codec=stream['codec_name'], audioCodecs=[item['codec_name'] for item in value['streams'] if item['codec_type'] == 'audio'])
        if include_container:
            common.update(durationSeconds=duration, container=value['format']['format_name'],
                          majorBrand=value.get('format', {}).get('tags', {}).get('major_brand', '').strip())
        if kind == "video":
            numerator, denominator = stream.get("avg_frame_rate", "0/1").split("/")
            fps = float(numerator) / float(denominator) if float(denominator) else None
            if fps is not None and (not math.isfinite(fps) or fps < 0):
                raise ValueError()
            return {**common, "width": stream["width"], "height": stream["height"], "frameRate": fps or None,
                    "hasAudio": any(item.get("codec_type") == "audio" for item in value["streams"])}
        return {**common, "sampleRate": int(stream["sample_rate"]), "channels": stream["channels"]}
    except (subprocess.SubprocessError, ValueError, TypeError, KeyError, StopIteration, OverflowError):
        raise ProjectError("无法读取视频或音频，请检查文件格式及完整性。") from None



def count_video_frames(path: Path, *, fps: int) -> int:
    require_ffprobe()
    try:
        output = subprocess.run(
            ['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe',
             '-select_streams', 'v:0', '-count_frames', '-show_entries',
             'stream=avg_frame_rate,nb_read_frames', '-of', 'json', str(path)],
            check=True, capture_output=True, timeout=90,
        )
        stream = json.loads(output.stdout)['streams'][0]
        count = int(stream['nb_read_frames'])
        if Fraction(stream['avg_frame_rate']) == fps and count > 0:
            return count
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, KeyError, IndexError, ValueError, ZeroDivisionError):
        raise ProjectError('无法核对源片的帧数或帧率。', 409, code='reference_invalid') from None
    raise ProjectError('计划帧率与实际源片不一致。', 409, code='reference_invalid')

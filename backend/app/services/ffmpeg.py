"""Dedicated FFmpeg service. All shell invocations of ffmpeg/ffprobe live here.

Nothing else in the app should call ffmpeg/ffprobe directly.
"""
from __future__ import annotations

import bisect
import json
import shutil
import subprocess
from pathlib import Path
from typing import List, Tuple


class FFmpegError(RuntimeError):
    def __init__(self, message: str, stderr: str = ""):
        super().__init__(message)
        self.stderr = stderr


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _run(cmd: List[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError as exc:
        raise FFmpegError("FFmpeg/ffprobe is not installed or not on PATH.") from exc
    except subprocess.CalledProcessError as exc:
        raise FFmpegError(
            f"ffmpeg command failed (exit {exc.returncode}).", stderr=exc.stderr or ""
        ) from exc


def probe(path: Path) -> dict:
    """Return duration, resolution, fps, codec info for a media file."""
    if not ffmpeg_available():
        raise FFmpegError("FFmpeg is not installed. Install it with `brew install ffmpeg`.")
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    result = _run(cmd)
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise FFmpegError("Could not parse media file (unsupported or corrupt).") from exc

    fmt = data.get("format", {})
    video_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)

    duration = float(fmt.get("duration", 0.0)) if fmt.get("duration") else None
    fps = None
    width = height = None
    if video_stream:
        width = video_stream.get("width")
        height = video_stream.get("height")
        rate = video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")
        if rate and rate != "0/0":
            num, _, den = rate.partition("/")
            try:
                fps = float(num) / float(den) if den else float(num)
            except (ValueError, ZeroDivisionError):
                fps = None

    if duration is None and audio_stream and audio_stream.get("duration"):
        duration = float(audio_stream["duration"])

    return {
        "duration": duration,
        "width": width,
        "height": height,
        "fps": fps,
        "has_video": video_stream is not None,
        "has_audio": audio_stream is not None,
        "video_codec": video_stream.get("codec_name") if video_stream else None,
        "audio_codec": audio_stream.get("codec_name") if audio_stream else None,
    }


def get_keyframe_timestamps(source: Path) -> List[float]:
    """Return the presentation timestamps of every video keyframe, sorted ascending.

    Used by the fast export path to decide whether a cut boundary can be
    served via stream copy (safe only when it lands at/near a real keyframe)
    or needs a frame-accurate re-encode.
    """
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-skip_frame", "nokey", "-show_entries", "frame=pts_time",
        "-of", "csv=p=0", str(source),
    ]
    result = _run(cmd)
    timestamps: List[float] = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            timestamps.append(float(line))
        except ValueError:
            continue
    return sorted(timestamps)


def _nearest_distance(ts: float, sorted_values: List[float]) -> float:
    if not sorted_values:
        return float("inf")
    idx = bisect.bisect_left(sorted_values, ts)
    candidates = []
    if idx < len(sorted_values):
        candidates.append(abs(sorted_values[idx] - ts))
    if idx > 0:
        candidates.append(abs(sorted_values[idx - 1] - ts))
    return min(candidates)


def extract_audio(source: Path, audio_out: Path, sample_rate: int = 16000) -> None:
    """Extract mono 16kHz WAV audio for transcription."""
    if not ffmpeg_available():
        raise FFmpegError("FFmpeg is not installed. Install it with `brew install ffmpeg`.")
    cmd = [
        "ffmpeg", "-y", "-i", str(source),
        "-vn", "-ac", "1", "-ar", str(sample_rate),
        "-f", "wav", str(audio_out),
    ]
    _run(cmd)


def _fmt_ts(seconds: float) -> str:
    return f"{seconds:.3f}"


_REENCODE_ARGS = [
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
    "-c:a", "aac", "-b:a", "192k",
    "-avoid_negative_ts", "make_zero",
]

KEYFRAME_TOLERANCE_DEFAULT = 0.08


def render_with_keep_ranges(
    source: Path,
    output: Path,
    keep_ranges: List[Tuple[float, float]],
    fast_export: bool = False,
    keyframe_tolerance: float = KEYFRAME_TOLERANCE_DEFAULT,
) -> None:
    """Produce `output` containing only the given keep_ranges from `source`, concatenated in order.

    Correctness matters more than speed, so the default path re-encodes every
    segment with identical settings (frame-accurate cuts anywhere) and then
    concatenates with a plain stream copy — a single encode pass total.

    When `fast_export` is True and the source is H.264/AAC, segments whose
    start lands within `keyframe_tolerance` seconds of a real keyframe are
    extracted via stream copy instead (no re-encode, no quality loss). If the
    resulting mixed-codec concat ever fails, we transparently fall back to a
    full re-encode concat rather than surfacing a broken export.
    """
    if not ffmpeg_available():
        raise FFmpegError("FFmpeg is not installed. Install it with `brew install ffmpeg`.")

    if not keep_ranges:
        raise FFmpegError("No content left to export — all segments were removed.")

    can_try_stream_copy = False
    keyframes: List[float] = []
    if fast_export:
        info = probe(source)
        can_try_stream_copy = info.get("video_codec") == "h264" and info.get("audio_codec") == "aac"
        if can_try_stream_copy:
            try:
                keyframes = get_keyframe_timestamps(source)
            except FFmpegError:
                can_try_stream_copy = False

    work_dir = output.parent / f".{output.stem}_segments"
    work_dir.mkdir(parents=True, exist_ok=True)
    segment_paths: List[Path] = []
    copied_count = 0
    try:
        for idx, (start, end) in enumerate(keep_ranges):
            dur = end - start
            if dur <= 0:
                continue
            seg_path = work_dir / f"seg_{idx:04d}.mp4"
            use_copy = can_try_stream_copy and _nearest_distance(start, keyframes) <= keyframe_tolerance

            cmd = ["ffmpeg", "-y", "-ss", _fmt_ts(start), "-i", str(source), "-t", _fmt_ts(dur)]
            cmd += ["-c", "copy"] if use_copy else _REENCODE_ARGS
            cmd += [str(seg_path)]
            _run(cmd)
            segment_paths.append(seg_path)
            copied_count += int(use_copy)

        if not segment_paths:
            raise FFmpegError("No content left to export — all segments were removed.")

        concat_list = work_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve()}'" for p in segment_paths) + "\n"
        )

        # All-re-encoded segments share identical settings, so a plain copy-concat
        # always splices them cleanly — that's the single-encode-pass default path.
        # Mixed copy/re-encode segments *usually* splice fine too; if not, fall back.
        copy_concat_cmd = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c", "copy", str(output),
        ]
        try:
            _run(copy_concat_cmd)
            return
        except FFmpegError:
            if not copied_count:
                raise  # no mixed codecs to blame — a real failure, don't mask it

        _run([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            *_REENCODE_ARGS, str(output),
        ])
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def render_preview(
    source: Path,
    output: Path,
    keep_ranges: List[Tuple[float, float]],
    max_duration: float = 60.0,
    scale_height: int = 480,
) -> None:
    """Fast, low-quality preview: same keep-range logic but downscaled and capped in length."""
    trimmed: List[Tuple[float, float]] = []
    total = 0.0
    for start, end in keep_ranges:
        if total >= max_duration:
            break
        seg_len = min(end - start, max_duration - total)
        if seg_len <= 0:
            continue
        trimmed.append((start, start + seg_len))
        total += seg_len

    if not trimmed:
        raise FFmpegError("Nothing to preview — all segments were removed or duration is zero.")

    work_dir = output.parent / f".{output.stem}_preview_segments"
    work_dir.mkdir(parents=True, exist_ok=True)
    segment_paths = []
    try:
        for idx, (start, end) in enumerate(trimmed):
            dur = end - start
            seg_path = work_dir / f"pseg_{idx:04d}.mp4"
            cmd = [
                "ffmpeg", "-y",
                "-ss", _fmt_ts(start), "-i", str(source), "-t", _fmt_ts(dur),
                "-vf", f"scale=-2:{scale_height}",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                "-c:a", "aac", "-b:a", "128k",
                "-avoid_negative_ts", "make_zero",
                str(seg_path),
            ]
            _run(cmd)
            segment_paths.append(seg_path)

        concat_list = work_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve()}'" for p in segment_paths) + "\n"
        )
        cmd = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c", "copy", str(output),
        ]
        _run(cmd)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

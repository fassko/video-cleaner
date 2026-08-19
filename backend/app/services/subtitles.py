"""SRT/VTT subtitle generation from a normalized Transcript.

Operates purely on the internal Transcript schema — no dependency on WhisperX
or ffmpeg. Segment-level timing is used (not word-level) since that reads far
better as subtitles; word-level timestamps are still what drives editing.
"""
from __future__ import annotations

from app.models.schemas import Transcript


def _srt_timestamp(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    if millis == 1000:
        millis = 0
        secs += 1
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _vtt_timestamp(seconds: float) -> str:
    return _srt_timestamp(seconds).replace(",", ".")


def to_srt(transcript: Transcript) -> str:
    lines = []
    for idx, segment in enumerate(transcript.segments, start=1):
        text = segment.text.strip()
        if not text:
            continue
        lines.append(str(idx))
        lines.append(f"{_srt_timestamp(segment.start)} --> {_srt_timestamp(segment.end)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def to_vtt(transcript: Transcript) -> str:
    lines = ["WEBVTT", ""]
    for segment in transcript.segments:
        text = segment.text.strip()
        if not text:
            continue
        lines.append(f"{_vtt_timestamp(segment.start)} --> {_vtt_timestamp(segment.end)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines).strip() + "\n"

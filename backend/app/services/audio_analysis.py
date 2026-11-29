"""Energy-based silence detection, calibrated to each recording's noise floor.

Ported from the cut-video skill: a fixed "-30 dB = silence" threshold is wrong for
most real recordings (a quiet room mic sits at -60 dB, a noisy laptop mic at -40).
Instead we measure the recording itself:

    floor F   = 10th percentile of loudness over 0.5 s windows (room tone)
    speech S  = 90th percentile of the same windows
    threshold = F + SILENCE_THRESHOLD_ABOVE_FLOOR (default +6 dB)

and anything quieter than the threshold for at least SILENCE_MIN_DURATION is
silence. If S - F is small (noisy room, music bed, heavy compression), energy
can't separate speech from background, so the analysis is marked unreliable and
callers fall back to transcript word gaps.

Only depends on numpy + the stdlib `wave` module; reads the 16 kHz mono WAV that
`ffmpeg.extract_audio` already produces for transcription.
"""
from __future__ import annotations

import logging
import wave
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from pydantic import BaseModel, Field

from app.config import settings

logger = logging.getLogger("video_cleaner.audio_analysis")

FRAME_SECONDS = 0.01  # loudness resolution
WINDOW_SECONDS = 0.5  # windows used to estimate floor / speech level
SMOOTH_FRAMES = 3  # 30 ms moving average so single quiet frames inside words don't count
_DB_EPS = 1e-10
# Windows quieter than this are digital silence (gated / muted audio) and would
# drag the floor estimate to -inf, so they're excluded from the percentile.
_DIGITAL_SILENCE_DB = -80.0


class AudioAnalysis(BaseModel):
    floor_db: float
    speech_db: float
    threshold_db: float
    reliable: bool
    silences: List[Tuple[float, float]] = Field(default_factory=list)


def _read_mono_wav(path: Path) -> Tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        if wf.getsampwidth() != 2:
            raise ValueError(f"Expected 16-bit PCM WAV, got {8 * wf.getsampwidth()}-bit")
        rate = wf.getframerate()
        channels = wf.getnchannels()
        data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1).astype(np.int16)
    return data, rate


def frame_power(samples: np.ndarray, rate: int) -> np.ndarray:
    """Mean power per FRAME_SECONDS frame, samples normalized to [-1, 1]."""
    frame_len = max(1, int(round(rate * FRAME_SECONDS)))
    n_frames = len(samples) // frame_len
    if n_frames == 0:
        return np.zeros(0)
    frames = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
    out = np.empty(n_frames)
    chunk = 100_000  # bounded memory on long recordings
    for i in range(0, n_frames, chunk):
        block = frames[i : i + chunk].astype(np.float32) / 32768.0
        out[i : i + chunk] = np.mean(block * block, axis=1)
    return out


def _to_db(power: np.ndarray) -> np.ndarray:
    return 10.0 * np.log10(power + _DB_EPS)


def _runs_below(mask: np.ndarray, min_frames: int) -> List[Tuple[int, int]]:
    """[start, end) frame index runs where mask is True, at least min_frames long."""
    padded = np.concatenate(([False], mask, [False]))
    edges = np.flatnonzero(np.diff(padded.astype(np.int8)))
    starts, ends = edges[0::2], edges[1::2]
    return [(int(s), int(e)) for s, e in zip(starts, ends) if e - s >= min_frames]


def analyze_power(
    power: np.ndarray,
    above_floor_db: float = settings.SILENCE_THRESHOLD_ABOVE_FLOOR,
    min_dynamic_range_db: float = settings.SILENCE_MIN_DYNAMIC_RANGE,
    min_silence: float = settings.SILENCE_MIN_DURATION,
    bridge_max: float = settings.SILENCE_BRIDGE_MAX,
) -> AudioAnalysis:
    """Core analysis on per-frame power, separated from file IO for testability."""
    per_window = max(1, int(round(WINDOW_SECONDS / FRAME_SECONDS)))
    n_windows = len(power) // per_window
    if n_windows < 4:
        return AudioAnalysis(floor_db=0.0, speech_db=0.0, threshold_db=0.0, reliable=False)

    window_db = _to_db(power[: n_windows * per_window].reshape(n_windows, per_window).mean(axis=1))
    audible = window_db[window_db > _DIGITAL_SILENCE_DB]
    if len(audible) < max(4, 0.05 * n_windows):
        return AudioAnalysis(floor_db=0.0, speech_db=0.0, threshold_db=0.0, reliable=False)

    floor_db = float(np.percentile(audible, 10))
    speech_db = float(np.percentile(audible, 90))
    threshold_db = floor_db + above_floor_db
    reliable = speech_db - floor_db >= min_dynamic_range_db

    silences: List[Tuple[float, float]] = []
    if reliable:
        kernel = np.ones(SMOOTH_FRAMES) / SMOOTH_FRAMES
        smoothed_db = _to_db(np.convolve(power, kernel, mode="same"))
        min_frames = max(1, int(round(min_silence / FRAME_SECONDS)))
        bridge_frames = int(round(bridge_max / FRAME_SECONDS))
        runs: List[Tuple[int, int]] = []
        for s, e in _runs_below(smoothed_db < threshold_db, 1):
            if runs and s - runs[-1][1] <= bridge_frames:
                runs[-1] = (runs[-1][0], e)
            else:
                runs.append((s, e))
        silences = [
            (round(s * FRAME_SECONDS, 3), round(e * FRAME_SECONDS, 3))
            for s, e in runs
            if e - s >= min_frames
        ]

    return AudioAnalysis(
        floor_db=round(floor_db, 1),
        speech_db=round(speech_db, 1),
        threshold_db=round(threshold_db, 1),
        reliable=reliable,
        silences=silences,
    )


def analyze_audio(path: Path) -> Optional[AudioAnalysis]:
    """Analyze a WAV file. Returns None (caller falls back to word gaps) on any failure."""
    try:
        samples, rate = _read_mono_wav(path)
        analysis = analyze_power(frame_power(samples, rate))
    except Exception:
        logger.exception("Silence analysis failed for %s; falling back to word gaps", path)
        return None
    logger.info(
        "Silence analysis: floor %.1f dB, speech %.1f dB, threshold %.1f dB, %s, %d silences",
        analysis.floor_db,
        analysis.speech_db,
        analysis.threshold_db,
        "reliable" if analysis.reliable else "UNRELIABLE (using word gaps)",
        len(analysis.silences),
    )
    return analysis

"""Additional edit detectors beyond the core filler-word dictionary.

Each detector consumes only the internal `Transcript` schema and produces
`Edit` objects, exactly like `filler_detection.detect_fillers` — they plug
into the same review UI and the same timeline pipeline. Kept in a separate
module so the conservative, well-understood filler detector stays simple.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from bisect import bisect_right
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Tuple

from app.config import settings
from app.models.schemas import Edit, Transcript, Word
from app.services.audio_analysis import AudioAnalysis
from app.services.filler_detection import normalize_word
from app.services.retake_detection import detect_retakes


@dataclass
class _TimedWord:
    word: Word
    normalized: str


def _timed_words(transcript: Transcript) -> List[_TimedWord]:
    """Flatten all aligned, non-empty words across segments in temporal order."""
    out: List[_TimedWord] = []
    for segment in transcript.segments:
        for word in segment.words:
            if word.start is None or word.end is None or not word.aligned:
                continue
            normalized = normalize_word(word.text)
            if not normalized:
                continue
            out.append(_TimedWord(word=word, normalized=normalized))
    return out


def _new_edit(edit_type: str, text: str, start: float, end: float, enabled: bool) -> Edit:
    return Edit(
        id=f"edit_{uuid.uuid4().hex[:8]}",
        type=edit_type,
        text=text,
        start=start,
        end=end,
        enabled=enabled,
    )


def detect_repeated_words(
    transcript: Transcript,
    max_gap: float = settings.REPEATED_WORD_MAX_GAP,
) -> List[Edit]:
    """Flag immediate single-word repeats ("I I think", "the the system").

    The first occurrence of the pair is marked for removal; the second is kept,
    since it's usually the more complete continuation of the sentence.
    """
    words = _timed_words(transcript)
    edits: List[Edit] = []
    for i in range(len(words) - 1):
        a, b = words[i], words[i + 1]
        if a.normalized != b.normalized:
            continue
        gap = b.word.start - a.word.end
        if gap < 0 or gap > max_gap:
            continue
        edits.append(
            _new_edit("repeated_word", a.word.text.strip(), a.word.start, a.word.end, enabled=True)
        )
    return edits


def _phrase_similarity(a: List[_TimedWord], b: List[_TimedWord]) -> float:
    """Character-level similarity of two normalized phrases (1.0 = identical)."""
    return SequenceMatcher(
        None, " ".join(w.normalized for w in a), " ".join(w.normalized for w in b)
    ).ratio()


def detect_false_starts(
    transcript: Transcript,
    max_phrase_words: int = settings.FALSE_START_MAX_PHRASE_WORDS,
    max_gap: float = settings.FALSE_START_MAX_GAP,
    default_enabled: bool = settings.FALSE_START_DEFAULT_ENABLED,
    min_similarity: float = settings.FALSE_START_SIMILARITY,
) -> List[Edit]:
    """Flag a short phrase (2+ words) that is immediately restarted.

    e.g. "we should go" "we should go tomorrow" -> the first "we should go" is
    a false start. Near-repeats count too ("I want to" -> "I wanted to",
    "I think we" -> "I think that we"): the restart may be one word longer and
    only needs `min_similarity` character-level similarity, but must begin with
    the same word. This is still a surface heuristic, not semantic analysis, so
    it defaults to disabled-for-removal (review required) unless configured
    otherwise — matches the "no ambiguous phrase auto-removal" rule.
    """
    words = _timed_words(transcript)
    edits: List[Edit] = []
    n = len(words)
    i = 0

    while i < n:
        match: Optional[int] = None
        # Longest phrase first, so "we should go / we should go" wins over "we should".
        for length in range(max_phrase_words, 1, -1):
            first = words[i : i + length]
            if len(first) < length:
                continue
            for restart_len in (length, length + 1):
                second = words[i + length : i + length + restart_len]
                if len(second) < restart_len:
                    continue
                if first[0].normalized != second[0].normalized:
                    continue
                gap = second[0].word.start - first[-1].word.end
                if gap < 0 or gap > max_gap:
                    continue
                if _phrase_similarity(first, second) >= min_similarity:
                    match = length
                    break
            if match:
                break

        if not match:
            i += 1
            continue

        first = words[i : i + match]
        text = " ".join(w.word.text.strip() for w in first)
        edits.append(
            _new_edit(
                "false_start",
                text,
                first[0].word.start,
                first[-1].word.end,
                enabled=default_enabled,
            )
        )
        # Resume at the restart itself so chained restarts
        # ("we should, we should, we should go") are each caught.
        i += match

    return edits


# Tiered dead-air trimming, ported from the cut-video skill's tone presets.
# Each tier is (gap_above_seconds, keep_seconds): a pause longer than
# gap_above is trimmed down to keep_seconds; the highest matching tier wins.
PauseTiers = List[Tuple[float, float]]

PAUSE_PRESETS: Dict[str, PauseTiers] = {
    "aggressive": [(0.25, 0.1), (1.0, 0.2), (3.0, 0.2)],
    "balanced": [(0.25, 0.3), (1.0, 0.8), (3.0, 0.5)],
    "sentimental": [(0.25, 0.5), (1.0, 1.5), (3.0, 1.0)],
    "documentary": [(1.0, 2.0), (3.0, 3.0)],
}
PAUSE_PRESET_NAMES = ("standard", *PAUSE_PRESETS.keys())


def pause_tiers(
    preset: Optional[str],
    threshold: float = settings.LONG_PAUSE_THRESHOLD,
    keep: float = settings.LONG_PAUSE_KEEP,
) -> PauseTiers:
    """Resolve a preset name to tiers. "standard"/None = the single configured threshold."""
    if preset in (None, "standard"):
        return [(threshold, keep)]
    try:
        return PAUSE_PRESETS[preset]
    except KeyError:
        raise ValueError(
            f"Unknown pause preset '{preset}'. Choose one of: {', '.join(PAUSE_PRESET_NAMES)}"
        ) from None


def _keep_for_gap(gap: float, tiers: PauseTiers) -> Optional[float]:
    keep = None
    for gap_above, tier_keep in sorted(tiers):
        if gap > gap_above:
            keep = tier_keep
    return keep


def _word_core(word: Word) -> float:
    duration = word.end - word.start  # type: ignore[operator]
    return max(settings.PAUSE_WORD_CORE_MIN, settings.PAUSE_WORD_CORE_FRACTION * duration)


def _word_gap_regions(words: List[_TimedWord]) -> List[Tuple[float, float]]:
    """Pause candidates from transcript timestamps alone: the gap between words."""
    return [
        (words[i].word.end, words[i + 1].word.start)  # type: ignore[misc]
        for i in range(len(words) - 1)
    ]


def _silence_regions(
    words: List[_TimedWord], silences: List[Tuple[float, float]]
) -> List[Tuple[float, float]]:
    """Pause candidates from measured silence, clipped clear of each word's core.

    Between two words the usable region runs from the end of the previous word's
    core to the start of the next word's core, so silence Whisper mislabelled as
    part of a stretched word is recovered, but a quiet word itself is never cut.
    Sound inside a gap (breath, laugh, untranscribed speech) is not silence, so
    it splits the gap and is kept.
    """
    starts = [s for s, _ in silences]
    regions: List[Tuple[float, float]] = []
    for i in range(len(words) - 1):
        prev, nxt = words[i].word, words[i + 1].word
        lo = prev.start + _word_core(prev)  # type: ignore[operator]
        hi = nxt.end - _word_core(nxt)  # type: ignore[operator]
        if hi <= lo:
            continue
        k = max(0, bisect_right(starts, lo) - 1)
        while k < len(silences) and silences[k][0] < hi:
            s, e = max(silences[k][0], lo), min(silences[k][1], hi)
            if e > s:
                regions.append((s, e))
            k += 1
    return regions


def detect_long_pauses(
    transcript: Transcript,
    threshold: float = settings.LONG_PAUSE_THRESHOLD,
    keep: float = settings.LONG_PAUSE_KEEP,
    preset: Optional[str] = None,
    analysis: Optional[AudioAnalysis] = None,
) -> List[Edit]:
    """Flag dead air and trim it down to a natural-sounding gap.

    With no preset (or "standard"), any pause longer than `threshold` is trimmed
    to `keep` seconds. A named preset applies tiered trimming instead (see
    PAUSE_PRESETS). The cut range is the middle portion of the pause — half of
    the kept gap is left on either side so the cut doesn't feel abrupt.

    Pauses come from measured silence when a reliable `analysis` is given
    (see audio_analysis), otherwise from the gaps between transcript words.
    """
    tiers = pause_tiers(preset, threshold, keep)
    words = _timed_words(transcript)
    if analysis is not None and analysis.reliable:
        regions = _silence_regions(words, analysis.silences)
    else:
        regions = _word_gap_regions(words)

    edits: List[Edit] = []
    for start, end in regions:
        gap_keep = _keep_for_gap(end - start, tiers)
        if gap_keep is None:
            continue
        half_keep = gap_keep / 2.0
        cut_start = start + half_keep
        cut_end = end - half_keep
        if cut_end <= cut_start:
            continue
        edits.append(_new_edit("long_pause", "(pause)", cut_start, cut_end, enabled=True))

    return edits


def detect_all_extras(
    transcript: Transcript,
    pause_preset: Optional[str] = None,
    analysis: Optional[AudioAnalysis] = None,
) -> List[Edit]:
    """Run every enabled extra detector and return a combined, time-sorted list."""
    edits: List[Edit] = []
    if settings.REPEATED_WORD_DETECTION_ENABLED:
        edits += detect_repeated_words(transcript)
    if settings.FALSE_START_DETECTION_ENABLED:
        edits += detect_false_starts(transcript)
    if settings.RETAKE_DETECTION_ENABLED:
        edits += detect_retakes(transcript)
    if settings.LONG_PAUSE_DETECTION_ENABLED:
        edits += detect_long_pauses(
            transcript, preset=pause_preset or settings.PAUSE_PRESET, analysis=analysis
        )
    edits.sort(key=lambda e: e.start)
    return edits

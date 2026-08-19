"""Additional edit detectors beyond the core filler-word dictionary.

Each detector consumes only the internal `Transcript` schema and produces
`Edit` objects, exactly like `filler_detection.detect_fillers` — they plug
into the same review UI and the same timeline pipeline. Kept in a separate
module so the conservative, well-understood filler detector stays simple.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import List

from app.config import settings
from app.models.schemas import Edit, Transcript, Word
from app.services.filler_detection import normalize_word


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


def detect_false_starts(
    transcript: Transcript,
    max_phrase_words: int = settings.FALSE_START_MAX_PHRASE_WORDS,
    max_gap: float = settings.FALSE_START_MAX_GAP,
    default_enabled: bool = settings.FALSE_START_DEFAULT_ENABLED,
) -> List[Edit]:
    """Flag a short phrase (2+ words) immediately restarted verbatim.

    e.g. "we should go" "we should go tomorrow" -> the first "we should go" is
    a false start. This is a heuristic exact-repeat match, not semantic
    analysis, so it defaults to disabled-for-removal (review required) unless
    configured otherwise — matches the "no ambiguous phrase auto-removal" rule.
    """
    words = _timed_words(transcript)
    edits: List[Edit] = []
    n = len(words)
    consumed_until = -1

    for length in range(2, max_phrase_words + 1):
        for i in range(0, n - 2 * length + 1):
            if i <= consumed_until:
                continue
            first = words[i : i + length]
            second = words[i + length : i + 2 * length]
            if [w.normalized for w in first] != [w.normalized for w in second]:
                continue
            gap = second[0].word.start - first[-1].word.end
            if gap < 0 or gap > max_gap:
                continue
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
            consumed_until = i + 2 * length - 1

    edits.sort(key=lambda e: e.start)
    return edits


def detect_long_pauses(
    transcript: Transcript,
    threshold: float = settings.LONG_PAUSE_THRESHOLD,
    keep: float = settings.LONG_PAUSE_KEEP,
) -> List[Edit]:
    """Flag dead air longer than `threshold` seconds, trimmed down to `keep` seconds.

    The cut range is the middle portion of the pause — a short natural gap of
    `keep` seconds is left on either side so the cut doesn't feel abrupt.
    """
    words = _timed_words(transcript)
    edits: List[Edit] = []
    half_keep = keep / 2.0

    for i in range(len(words) - 1):
        prev_end = words[i].word.end
        next_start = words[i + 1].word.start
        gap = next_start - prev_end
        if gap <= threshold:
            continue
        cut_start = prev_end + half_keep
        cut_end = next_start - half_keep
        if cut_end <= cut_start:
            continue
        edits.append(_new_edit("long_pause", "(pause)", cut_start, cut_end, enabled=True))

    return edits


def detect_all_extras(transcript: Transcript) -> List[Edit]:
    """Run every enabled extra detector and return a combined, time-sorted list."""
    edits: List[Edit] = []
    if settings.REPEATED_WORD_DETECTION_ENABLED:
        edits += detect_repeated_words(transcript)
    if settings.FALSE_START_DETECTION_ENABLED:
        edits += detect_false_starts(transcript)
    if settings.LONG_PAUSE_DETECTION_ENABLED:
        edits += detect_long_pauses(transcript)
    edits.sort(key=lambda e: e.start)
    return edits

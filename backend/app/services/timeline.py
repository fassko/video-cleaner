"""Timeline processing: turns enabled Edit objects into keep-ranges for the FFmpeg renderer.

This module knows nothing about WhisperX or FFmpeg — it only operates on plain
(start, end) float ranges and the Edit schema. That keeps it swappable/testable.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from typing import List, Optional, Sequence, Tuple

from app.config import settings
from app.models.schemas import Edit, Transcript

Range = Tuple[float, float]

# Edit types whose range is already the exact region to remove. Padding them would
# only eat into the natural gap the pause detector deliberately leaves behind.
_UNPADDED_TYPES = {"long_pause"}
_CONTAINMENT_EPS = 0.02


def apply_padding(
    start: float, end: float, duration: float, pad_before: float, pad_after: float
) -> Tuple[float, float]:
    """Pad a range, clamped to [0, duration]."""
    new_start = max(0.0, start - pad_before)
    new_end = min(duration, end + pad_after)
    if new_end < new_start:
        new_end = new_start
    return new_start, new_end


def merge_ranges(
    ranges: List[Tuple[float, float]], merge_threshold: float = 0.0
) -> List[Tuple[float, float]]:
    """Sort and merge overlapping or near-adjacent ranges.

    Two ranges merge if the gap between them is <= merge_threshold.
    """
    if not ranges:
        return []
    sorted_ranges = sorted(ranges, key=lambda r: r[0])
    merged = [list(sorted_ranges[0])]
    for start, end in sorted_ranges[1:]:
        last = merged[-1]
        if start - last[1] <= merge_threshold:
            last[1] = max(last[1], end)
        else:
            merged.append([start, end])
    return [(s, e) for s, e in merged]


def kept_word_ranges(transcript: Optional[Transcript], edits: Sequence[Edit]) -> List[Range]:
    """(start, end) of every timed word that no enabled edit removes, sorted by start."""
    if transcript is None:
        return []
    removed = merge_ranges([(e.start, e.end) for e in edits if e.enabled])
    removed_starts = [r[0] for r in removed]
    kept: List[Range] = []
    for segment in transcript.segments:
        for w in segment.words:
            if w.start is None or w.end is None or not w.aligned:
                continue
            i = bisect_right(removed_starts, w.start + _CONTAINMENT_EPS) - 1
            if i >= 0 and w.end <= removed[i][1] + _CONTAINMENT_EPS:
                continue
            kept.append((w.start, w.end))
    kept.sort()
    return kept


def _guard_against_kept_words(
    start: float,
    end: float,
    edit: Edit,
    kept_starts: List[float],
    kept_ends: List[float],
    guard_before: float,
    guard_after: float,
) -> Range:
    """Shrink a padded cut so it stays clear of the neighbouring kept words.

    Never shrinks inside the edit's own range — only the padding is given back.
    """
    i = bisect_right(kept_ends, edit.start + _CONTAINMENT_EPS) - 1
    if i >= 0:
        start = max(start, min(edit.start, kept_ends[i] + guard_after))
    j = bisect_left(kept_starts, edit.end - _CONTAINMENT_EPS)
    if j < len(kept_starts):
        end = min(end, max(edit.end, kept_starts[j] - guard_before))
    return start, end


def build_cut_ranges(
    edits: List[Edit],
    duration: float,
    pad_before: float,
    pad_after: float,
    merge_threshold: float,
    kept_words: Optional[List[Range]] = None,
    guard_before: float = settings.KEPT_WORD_GUARD_BEFORE,
    guard_after: float = settings.KEPT_WORD_GUARD_AFTER,
) -> List[Range]:
    """Convert enabled edits into padded, clamped, merged cut ranges.

    If `kept_words` is given, padding is trimmed back so a cut never starts
    within `guard_after` of a kept word's end or ends within `guard_before` of
    a kept word's onset.
    """
    kept_words = kept_words or []
    kept_starts = [w[0] for w in kept_words]
    kept_ends = sorted(w[1] for w in kept_words)

    raw: List[Range] = []
    for e in edits:
        if not e.enabled:
            continue
        if e.type in _UNPADDED_TYPES:
            start, end = apply_padding(e.start, e.end, duration, 0.0, 0.0)
        else:
            start, end = apply_padding(e.start, e.end, duration, pad_before, pad_after)
        if kept_words:
            start, end = _guard_against_kept_words(
                start, end, e, kept_starts, kept_ends, guard_before, guard_after
            )
        if end > start:
            raw.append((start, end))
    return merge_ranges(raw, merge_threshold)


def cuts_to_keep_ranges(
    cut_ranges: List[Tuple[float, float]], duration: float
) -> List[Tuple[float, float]]:
    """Invert cut ranges (things to remove) into keep ranges (things to retain)."""
    keep: List[Tuple[float, float]] = []
    cursor = 0.0
    for start, end in sorted(cut_ranges, key=lambda r: r[0]):
        start = max(0.0, min(start, duration))
        end = max(0.0, min(end, duration))
        if start > cursor:
            keep.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < duration:
        keep.append((cursor, duration))
    return [(s, e) for s, e in keep if e > s]


def compute_keep_ranges(
    edits: List[Edit],
    duration: float,
    pad_before: float,
    pad_after: float,
    merge_threshold: float,
    kept_words: Optional[List[Range]] = None,
) -> Tuple[List[Range], List[Range]]:
    """Full pipeline: edits -> cut ranges -> keep ranges. Returns (cut_ranges, keep_ranges)."""
    cut_ranges = build_cut_ranges(
        edits, duration, pad_before, pad_after, merge_threshold, kept_words=kept_words
    )
    keep_ranges = cuts_to_keep_ranges(cut_ranges, duration)
    return cut_ranges, keep_ranges


def total_removed_duration(cut_ranges: List[Tuple[float, float]]) -> float:
    return sum(end - start for start, end in cut_ranges)

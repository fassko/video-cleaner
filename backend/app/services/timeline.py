"""Timeline processing: turns enabled Edit objects into keep-ranges for the FFmpeg renderer.

This module knows nothing about WhisperX or FFmpeg — it only operates on plain
(start, end) float ranges and the Edit schema. That keeps it swappable/testable.
"""
from __future__ import annotations

from typing import List, Tuple

from app.models.schemas import Edit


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


def build_cut_ranges(
    edits: List[Edit],
    duration: float,
    pad_before: float,
    pad_after: float,
    merge_threshold: float,
) -> List[Tuple[float, float]]:
    """Convert enabled edits into padded, clamped, merged cut ranges."""
    raw = [
        apply_padding(e.start, e.end, duration, pad_before, pad_after)
        for e in edits
        if e.enabled
    ]
    raw = [r for r in raw if r[1] > r[0]]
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
) -> Tuple[List[Tuple[float, float]], List[Tuple[float, float]]]:
    """Full pipeline: edits -> cut ranges -> keep ranges. Returns (cut_ranges, keep_ranges)."""
    cut_ranges = build_cut_ranges(edits, duration, pad_before, pad_after, merge_threshold)
    keep_ranges = cuts_to_keep_ranges(cut_ranges, duration)
    return cut_ranges, keep_ranges


def total_removed_duration(cut_ranges: List[Tuple[float, float]]) -> float:
    return sum(end - start for start, end in cut_ranges)

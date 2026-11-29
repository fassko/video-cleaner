import pytest

from app.models.schemas import Edit
from app.services.timeline import (
    apply_padding,
    build_cut_ranges,
    compute_keep_ranges,
    cuts_to_keep_ranges,
    merge_ranges,
    total_removed_duration,
)


def make_edit(start, end, enabled=True, text="um"):
    return Edit(id=f"e_{start}", type="filler", text=text, start=start, end=end, enabled=enabled)


def test_merge_ranges_within_threshold():
    ranges = [(10.0, 10.3), (10.32, 10.6)]
    merged = merge_ranges(ranges, merge_threshold=0.05)
    assert merged == [(10.0, 10.6)]


def test_merge_ranges_outside_threshold_stay_separate():
    ranges = [(10.0, 10.3), (10.5, 10.8)]
    merged = merge_ranges(ranges, merge_threshold=0.05)
    assert merged == [(10.0, 10.3), (10.5, 10.8)]


def test_merge_ranges_overlapping():
    ranges = [(1.0, 3.0), (2.0, 4.0)]
    merged = merge_ranges(ranges, merge_threshold=0.0)
    assert merged == [(1.0, 4.0)]


def test_keep_range_generation():
    duration = 60.0
    cuts = [(10.0, 12.0), (20.0, 21.0)]
    keep = cuts_to_keep_ranges(cuts, duration)
    assert keep == [(0.0, 10.0), (12.0, 20.0), (21.0, 60.0)]


def test_keep_range_generation_cut_at_start_and_end():
    duration = 30.0
    cuts = [(0.0, 2.0), (28.0, 30.0)]
    keep = cuts_to_keep_ranges(cuts, duration)
    assert keep == [(2.0, 28.0)]


def test_padding_does_not_go_below_zero():
    start, end = apply_padding(0.05, 0.3, duration=60.0, pad_before=0.2, pad_after=0.06)
    assert start == 0.0
    assert end == pytest.approx(0.36)


def test_padding_does_not_exceed_duration():
    start, end = apply_padding(59.9, 59.98, duration=60.0, pad_before=0.06, pad_after=0.5)
    assert end == 60.0
    assert start == pytest.approx(59.84)


def test_build_cut_ranges_skips_disabled_edits():
    edits = [make_edit(12.31, 12.62, enabled=True), make_edit(38.2, 38.4, enabled=False)]
    cuts = build_cut_ranges(edits, duration=60.0, pad_before=0.06, pad_after=0.06, merge_threshold=0.05)
    assert len(cuts) == 1
    assert cuts[0] == pytest.approx((12.25, 12.68), abs=1e-6)


def test_compute_keep_ranges_end_to_end():
    edits = [make_edit(12.31, 12.62), make_edit(12.66, 12.9)]
    duration = 20.0
    cut_ranges, keep_ranges = compute_keep_ranges(
        edits, duration, pad_before=0.06, pad_after=0.06, merge_threshold=0.05
    )
    # Padded: (12.25, 12.68) and (12.60, 12.96) -> overlap -> merges into one
    assert len(cut_ranges) == 1
    assert keep_ranges[0] == (0.0, cut_ranges[0][0])
    assert keep_ranges[-1][1] == duration


def test_total_removed_duration():
    assert total_removed_duration([(1.0, 2.0), (3.0, 3.5)]) == pytest.approx(1.5)


def _transcript(words):
    from app.models.schemas import Segment, Transcript, Word

    ws = [Word(text=t, start=s, end=e) for t, s, e in words]
    return Transcript(segments=[Segment(start=ws[0].start, end=ws[-1].end, text="", words=ws)])


def test_kept_word_ranges_excludes_removed_words():
    from app.services.timeline import kept_word_ranges

    t = _transcript([("so", 0.0, 0.3), ("um", 0.32, 0.5), ("yes", 0.52, 0.8)])
    edits = [make_edit(0.32, 0.5)]
    assert kept_word_ranges(t, edits) == [(0.0, 0.3), (0.52, 0.8)]
    # a disabled edit keeps the word
    assert len(kept_word_ranges(t, [make_edit(0.32, 0.5, enabled=False)])) == 3


def test_padding_never_eats_into_kept_neighbours():
    from app.services.timeline import kept_word_ranges

    t = _transcript([("so", 0.0, 0.3), ("um", 0.32, 0.5), ("yes", 0.52, 0.8)])
    edits = [make_edit(0.32, 0.5)]
    kept = kept_word_ranges(t, edits)
    cuts = build_cut_ranges(edits, 10.0, 0.06, 0.06, 0.05, kept_words=kept,
                            guard_before=0.03, guard_after=0.05)
    # padding would give (0.26, 0.56); guard can't go past the edit itself,
    # so the cut collapses to the edit's own bounds on both sides.
    assert cuts == [(0.32, 0.5)]


def test_padding_kept_where_there_is_room():
    from app.services.timeline import kept_word_ranges

    t = _transcript([("so", 0.0, 0.3), ("um", 0.6, 0.8), ("yes", 1.2, 1.5)])
    edits = [make_edit(0.6, 0.8)]
    cuts = build_cut_ranges(edits, 10.0, 0.06, 0.06, 0.05,
                            kept_words=kept_word_ranges(t, edits),
                            guard_before=0.03, guard_after=0.05)
    assert cuts == [(pytest.approx(0.54), pytest.approx(0.86))]


def test_guard_trims_padding_partially():
    from app.services.timeline import kept_word_ranges

    t = _transcript([("so", 0.0, 0.3), ("um", 0.38, 0.6), ("yes", 0.65, 0.9)])
    edits = [make_edit(0.38, 0.6)]
    cuts = build_cut_ranges(edits, 10.0, 0.06, 0.06, 0.05,
                            kept_words=kept_word_ranges(t, edits),
                            guard_before=0.03, guard_after=0.05)
    # start: max(0.32, 0.30+0.05=0.35) ; end: min(0.66, 0.65-0.03=0.62)
    assert cuts == [(pytest.approx(0.35), pytest.approx(0.62))]


def test_pause_edits_are_not_padded():
    pause = Edit(id="p", type="long_pause", text="(pause)", start=2.0, end=3.0)
    assert build_cut_ranges([pause], 10.0, 0.06, 0.06, 0.05) == [(2.0, 3.0)]

import pytest


from app.models.schemas import Segment, Transcript, Word
from app.services.extra_detectors import (
    detect_false_starts,
    detect_long_pauses,
    detect_repeated_words,
)


def _transcript_from_words(words_with_ts):
    words = [Word(text=t, start=s, end=e, aligned=True) for t, s, e in words_with_ts]
    seg = Segment(start=words[0].start, end=words[-1].end, text=" ".join(w.text for w in words), words=words)
    return Transcript(language="en", duration=words[-1].end, segments=[seg])


def test_detects_immediate_single_word_repeat():
    transcript = _transcript_from_words([
        ("we", 0.0, 0.2),
        ("we", 0.25, 0.45),
        ("should", 0.5, 0.8),
        ("go", 0.85, 1.0),
    ])
    edits = detect_repeated_words(transcript, max_gap=0.5)
    assert len(edits) == 1
    assert edits[0].type == "repeated_word"
    assert edits[0].start == 0.0
    assert edits[0].end == 0.2


def test_repeated_words_ignores_distant_repeats():
    transcript = _transcript_from_words([
        ("we", 0.0, 0.2),
        ("should", 0.5, 0.8),
        ("we", 5.0, 5.2),
    ])
    edits = detect_repeated_words(transcript, max_gap=0.5)
    assert edits == []


def test_detects_long_pause_and_trims_to_keep_window():
    transcript = _transcript_from_words([
        ("hello", 0.0, 0.5),
        ("world", 3.0, 3.5),
    ])
    edits = detect_long_pauses(transcript, threshold=1.0, keep=0.4)
    assert len(edits) == 1
    edit = edits[0]
    assert edit.type == "long_pause"
    # gap is 0.5 -> 3.0, cut is the middle, keeping 0.2s on each side
    assert edit.start == 0.7
    assert edit.end == 2.8


def test_short_pause_not_flagged():
    transcript = _transcript_from_words([
        ("hello", 0.0, 0.5),
        ("world", 0.9, 1.2),
    ])
    edits = detect_long_pauses(transcript, threshold=1.0, keep=0.4)
    assert edits == []


def test_detects_false_start_phrase_restart():
    transcript = _transcript_from_words([
        ("we", 0.0, 0.2),
        ("should", 0.2, 0.5),
        ("go", 0.5, 0.7),
        ("we", 0.75, 0.95),
        ("should", 0.95, 1.25),
        ("go", 1.25, 1.45),
        ("tomorrow", 1.5, 1.9),
    ])
    edits = detect_false_starts(transcript, max_phrase_words=4, max_gap=0.5, default_enabled=False)
    assert len(edits) == 1
    assert edits[0].type == "false_start"
    assert edits[0].enabled is False
    assert edits[0].start == 0.0
    assert edits[0].end == 0.7


def test_false_starts_respects_default_enabled_flag():
    transcript = _transcript_from_words([
        ("go", 0.0, 0.2),
        ("there", 0.2, 0.5),
        ("go", 0.55, 0.75),
        ("there", 0.75, 1.05),
    ])
    edits = detect_false_starts(transcript, max_phrase_words=4, max_gap=0.5, default_enabled=True)
    assert len(edits) == 1
    assert edits[0].enabled is True


def test_false_start_near_repeat_with_inflection():
    # "I want to" -> "I wanted to show": not verbatim, but clearly a restart.
    transcript = _transcript_from_words([
        ("I", 0.0, 0.1),
        ("want", 0.1, 0.3),
        ("to", 0.3, 0.4),
        ("I", 0.6, 0.7),
        ("wanted", 0.7, 1.0),
        ("to", 1.0, 1.1),
        ("show", 1.1, 1.4),
    ])
    edits = detect_false_starts(transcript, max_phrase_words=4, max_gap=0.5)
    assert len(edits) == 1
    assert edits[0].start == 0.0
    assert edits[0].end == 0.4


def test_false_start_restart_one_word_longer():
    # "I think we" -> "I think that we"
    transcript = _transcript_from_words([
        ("I", 0.0, 0.1),
        ("think", 0.1, 0.4),
        ("we", 0.4, 0.5),
        ("I", 0.7, 0.8),
        ("think", 0.8, 1.1),
        ("that", 1.1, 1.3),
        ("we", 1.3, 1.4),
    ])
    edits = detect_false_starts(transcript, max_phrase_words=4, max_gap=0.5)
    assert len(edits) == 1
    assert edits[0].text == "I think we"


def test_false_start_requires_same_first_word():
    transcript = _transcript_from_words([
        ("we", 0.0, 0.2),
        ("should", 0.2, 0.5),
        ("he", 0.6, 0.8),
        ("should", 0.8, 1.1),
    ])
    assert detect_false_starts(transcript, max_phrase_words=4, max_gap=0.5) == []


def test_false_start_exact_only_when_similarity_is_one():
    transcript = _transcript_from_words([
        ("I", 0.0, 0.1),
        ("want", 0.1, 0.3),
        ("I", 0.5, 0.6),
        ("wanted", 0.6, 0.9),
    ])
    assert detect_false_starts(transcript, max_gap=0.5, min_similarity=1.0) == []


def test_chained_false_starts_each_flagged():
    transcript = _transcript_from_words([
        ("we", 0.0, 0.2), ("should", 0.2, 0.5),
        ("we", 0.6, 0.8), ("should", 0.8, 1.1),
        ("we", 1.2, 1.4), ("should", 1.4, 1.7), ("go", 1.7, 1.9),
    ])
    edits = detect_false_starts(transcript, max_phrase_words=4, max_gap=0.5)
    assert [(e.start, e.end) for e in edits] == [(0.0, 0.5), (0.6, 1.1)]


def _two_words_with_gap(gap):
    return _transcript_from_words([("hello", 0.0, 0.5), ("world", 0.5 + gap, 1.0 + gap)])


def test_aggressive_preset_trims_short_gaps():
    edits = detect_long_pauses(_two_words_with_gap(0.6), preset="aggressive")
    assert len(edits) == 1
    # keep 0.1 -> 0.05 left on each side
    assert edits[0].start == pytest.approx(0.55)
    assert edits[0].end == pytest.approx(1.05)


def test_preset_tiers_pick_highest_matching_tier():
    # 2s gap falls in the 1–3s tier: balanced keeps 0.8
    edits = detect_long_pauses(_two_words_with_gap(2.0), preset="balanced")
    assert edits[0].end - edits[0].start == pytest.approx(2.0 - 0.8)
    # >3s tier: balanced keeps 0.5
    edits = detect_long_pauses(_two_words_with_gap(4.0), preset="balanced")
    assert edits[0].end - edits[0].start == pytest.approx(4.0 - 0.5)


def test_documentary_preset_leaves_short_pauses_alone():
    assert detect_long_pauses(_two_words_with_gap(0.8), preset="documentary") == []
    # 1.5s gap would be trimmed to 2s -> nothing to cut
    assert detect_long_pauses(_two_words_with_gap(1.5), preset="documentary") == []


def test_gap_below_every_tier_untouched():
    assert detect_long_pauses(_two_words_with_gap(0.2), preset="aggressive") == []


def test_standard_preset_matches_threshold_behaviour():
    a = detect_long_pauses(_two_words_with_gap(2.5), threshold=1.0, keep=0.4)
    b = detect_long_pauses(_two_words_with_gap(2.5), threshold=1.0, keep=0.4, preset="standard")
    assert [(e.start, e.end) for e in a] == [(e.start, e.end) for e in b]


def test_unknown_preset_raises():
    with pytest.raises(ValueError):
        detect_long_pauses(_two_words_with_gap(2.0), preset="nope")

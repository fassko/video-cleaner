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

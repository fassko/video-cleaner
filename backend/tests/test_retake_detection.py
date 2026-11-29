from app.models.schemas import Segment, Transcript, Word
from app.services.retake_detection import detect_retakes

FILLERS = ["um", "uh"]


def _transcript(text_and_times):
    """[(sentence, start, word_dur, word_gap)] -> one segment, evenly timed words."""
    words = []
    for sentence, start, dur, gap in text_and_times:
        t = start
        for w in sentence.split():
            words.append(Word(text=w, start=round(t, 3), end=round(t + dur, 3)))
            t += dur + gap
    seg = Segment(start=words[0].start, end=words[-1].end, text="", words=words)
    return Transcript(language="en", duration=words[-1].end, segments=[seg])


def _detect(t, **kw):
    kw.setdefault("filler_words", FILLERS)
    return detect_retakes(t, **kw)


def test_truncated_take_then_full_retake():
    t = _transcript([
        ("So today we're going to.", 0.0, 0.2, 0.05),
        ("So today we're going to talk about the release.", 3.0, 0.2, 0.05),
    ])
    edits = _detect(t)
    assert len(edits) == 2
    first, last = edits
    assert first.group_id == last.group_id is not None
    assert first.type == "retake"
    assert first.start == 0.0
    assert first.enabled is False and last.enabled is False  # review by default
    assert last.start == 3.0


def test_default_enabled_cuts_earlier_takes_only():
    t = _transcript([
        ("So today we're going to.", 0.0, 0.2, 0.05),
        ("So today we're going to talk.", 3.0, 0.2, 0.05),
    ])
    first, last = _detect(t, default_enabled=True)
    assert first.enabled is True
    assert last.enabled is False


def test_three_takes_form_one_group():
    t = _transcript([
        ("Welcome back to the channel.", 0.0, 0.2, 0.05),
        ("Welcome back to my channel.", 5.0, 0.2, 0.05),
        ("Welcome back to the channel everyone.", 10.0, 0.2, 0.05),
    ])
    edits = _detect(t)
    assert len(edits) == 3
    assert len({e.group_id for e in edits}) == 1


def test_chatter_between_takes_is_folded_into_cut():
    t = _transcript([
        ("Our new release ships today.", 0.0, 0.2, 0.05),
        ("Ugh sorry.", 2.0, 0.2, 0.05),
        ("Our new release ships tomorrow.", 4.0, 0.2, 0.05),
    ])
    first, last = _detect(t)
    # "Ugh sorry." ends at 2.0 + 0.2 + 0.05 + 0.2 = 2.45
    assert first.end == 2.45
    assert last.start == 4.0


def test_long_content_between_takes_is_not_folded():
    middle = "This is a completely different and rather long sentence here."
    t = _transcript([
        ("Our new release ships today.", 0.0, 0.2, 0.05),
        (middle, 2.0, 0.2, 0.05),
        ("Our new release ships tomorrow.", 8.0, 0.2, 0.05),
    ])
    first, _ = _detect(t)
    assert first.end == 1.2  # ends with its own last word


def test_outside_window_not_grouped():
    t = _transcript([
        ("Our new release ships today.", 0.0, 0.2, 0.05),
        ("Our new release ships today.", 90.0, 0.2, 0.05),
    ])
    assert _detect(t, window=60.0) == []


def test_different_opener_not_grouped():
    t = _transcript([
        ("We shipped the new release today.", 0.0, 0.2, 0.05),
        ("They shipped the new release today.", 3.0, 0.2, 0.05),
    ])
    assert _detect(t) == []


def test_dissimilar_sentences_with_same_opener_not_grouped():
    t = _transcript([
        ("I think the design is great and simple.", 0.0, 0.2, 0.05),
        ("I think we should order lunch now please.", 4.0, 0.2, 0.05),
    ])
    assert _detect(t) == []


def test_fillers_ignored_for_matching():
    t = _transcript([
        ("So um today we're going.", 0.0, 0.2, 0.05),
        ("So today we're going to talk.", 3.0, 0.2, 0.05),
    ])
    assert len(_detect(t)) == 2


def test_sentences_split_on_silence_without_punctuation():
    t = _transcript([
        ("our new release ships", 0.0, 0.2, 0.05),
        ("our new release ships today", 3.0, 0.2, 0.05),
    ])
    assert len(_detect(t)) == 2


def test_short_sentences_ignored():
    t = _transcript([
        ("Thank you.", 0.0, 0.2, 0.05),
        ("Thank you.", 3.0, 0.2, 0.05),
    ])
    assert _detect(t) == []


def test_far_reference_back_is_not_a_retake():
    # Real-world false positive: the speaker returns to the same example ~40s later.
    middle = " ".join(["word"] * 40) + "."
    t = _transcript([
        ("and for instance how much we can", 0.0, 0.2, 0.05),
        (middle, 3.0, 0.2, 0.05),
        ("and for instance we can ask how much we can redeem it gives us all the questions here.",
         20.0, 0.2, 0.05),
    ])
    assert _detect(t) == []


def test_far_full_restatement_is_a_retake():
    middle = " ".join(["word"] * 40) + "."
    t = _transcript([
        ("Our new release ships today with three features.", 0.0, 0.2, 0.05),
        (middle, 3.0, 0.2, 0.05),
        ("Our new release ships today with four features.", 20.0, 0.2, 0.05),
    ])
    assert len(_detect(t)) == 2

from app.models.schemas import Segment, Transcript, Word
from app.services.filler_detection import detect_fillers, normalize_word

FILLER_WORDS = ["um", "umm", "uh", "uhh", "erm", "er", "hmm"]


def _transcript_from_words(words_with_ts):
    words = [Word(text=t, start=s, end=e, aligned=True) for t, s, e in words_with_ts]
    seg = Segment(start=words[0].start, end=words[-1].end, text=" ".join(w.text for w in words), words=words)
    return Transcript(language="en", duration=words[-1].end, segments=[seg])


def test_detects_um_and_uh():
    transcript = _transcript_from_words([
        ("So", 0.0, 0.2),
        ("um", 0.3, 0.5),
        ("today", 0.6, 0.9),
        ("uh", 1.0, 1.2),
        ("we're", 1.3, 1.5),
        ("testing", 1.6, 2.0),
        ("this.", 2.1, 2.3),
    ])
    edits = detect_fillers(transcript, FILLER_WORDS)
    fillers = [e.text for e in edits]
    assert fillers == ["um", "uh"]


def test_ignores_punctuation_and_case():
    transcript = _transcript_from_words([
        ("Um,", 0.0, 0.3),
        ("UH.", 0.4, 0.6),
        ("word", 0.7, 0.9),
    ])
    edits = detect_fillers(transcript, FILLER_WORDS)
    assert len(edits) == 2


def test_skips_unaligned_words():
    words = [
        Word(text="um", start=None, end=None, aligned=False),
        Word(text="word", start=1.0, end=1.2, aligned=True),
    ]
    seg = Segment(start=0.0, end=1.2, text="um word", words=words)
    transcript = Transcript(language="en", duration=1.2, segments=[seg])
    edits = detect_fillers(transcript, FILLER_WORDS)
    assert edits == []


def test_normalize_word():
    assert normalize_word("Um,") == "um"
    assert normalize_word("  UH.  ") == "uh"
    assert normalize_word("hello") == "hello"


def test_non_filler_words_not_flagged():
    transcript = _transcript_from_words([
        ("basically", 0.0, 0.5),
        ("actually", 0.6, 1.0),
    ])
    edits = detect_fillers(transcript, FILLER_WORDS)
    assert edits == []

import pytest

from app.models.schemas import Segment, Transcript, Word
from app.services import alignment
from app.services.alignment import apply_alignment, map_words, resolve_aligner


def _words(*texts):
    return [Word(text=t, start=float(i), end=i + 0.5) for i, t in enumerate(texts)]


def test_map_words_equal_tokens_with_offset():
    words = _words("Hello,", "world.")
    mfa = [(0.10, 0.40, "hello"), (0.50, 0.90, "world")]
    assert map_words(words, mfa, offset=10.0) == {0: (10.1, 10.4), 1: (10.5, 10.9)}


def test_map_words_unk_mapped_positionally():
    words = _words("the", "FXRP", "token")
    mfa = [(0.0, 0.1, "the"), (0.1, 0.6, "<unk>"), (0.6, 0.9, "token")]
    assert map_words(words, mfa, 0.0)[1] == (0.1, 0.6)


def test_map_words_hyphen_split_takes_combined_span():
    words = _words("a", "state-of-the-art", "tool")
    mfa = [(0.0, 0.1, "a"), (0.1, 0.3, "state"), (0.3, 0.4, "of"),
           (0.4, 0.5, "the"), (0.5, 0.8, "art"), (0.8, 1.0, "tool")]
    m = map_words(words, mfa, 0.0)
    assert m[1] == (0.1, 0.8)
    assert m[2] == (0.8, 1.0)


def test_map_words_unmatched_word_left_out():
    words = _words("we", "go", "now")
    mfa = [(0.0, 0.2, "we"), (0.5, 0.8, "now")]  # MFA dropped "go"
    assert set(map_words(words, mfa, 0.0)) == {0, 2}


def _transcript(*words):
    return Transcript(language="en", segments=[Segment(start=0, end=10, text="", words=list(words))])


def test_apply_alignment_retimes_and_guards_large_shifts():
    t = _transcript(Word(text="a", start=1.0, end=1.3), Word(text="b", start=2.0, end=2.4))
    new, retimed, total = apply_alignment(t, {0: (0.95, 1.25), 1: (5.0, 5.3)}, max_shift=1.0)
    assert (retimed, total) == (1, 2)
    w = new.segments[0].words
    assert (w[0].start, w[0].end) == (0.95, 1.25)
    assert (w[1].start, w[1].end) == (2.0, 2.4)  # 3s jump rejected
    assert t.segments[0].words[0].start == 1.0  # original untouched


def test_apply_alignment_fills_previously_unaligned_word():
    t = _transcript(Word(text="a", start=None, end=None, aligned=False))
    new, retimed, _ = apply_alignment(t, {0: (1.0, 1.2)})
    assert retimed == 1 and new.segments[0].words[0].aligned is True


@pytest.fixture
def mfa_ready(monkeypatch):
    monkeypatch.setattr(alignment, "mfa_status",
                        lambda: {"available": True, "reason": None, "languages": ["en"]})


@pytest.fixture
def mfa_missing(monkeypatch):
    monkeypatch.setattr(alignment, "mfa_status",
                        lambda: {"available": False, "reason": "not installed", "languages": []})


def test_resolve_auto_uses_mfa_when_ready(mfa_ready):
    assert resolve_aligner("auto", "en") == (True, None)


def test_resolve_auto_skips_quietly_for_unsupported_language(mfa_ready):
    assert resolve_aligner("auto", "lv") == (False, None)


def test_resolve_explicit_mfa_explains_why_not(mfa_missing):
    run, note = resolve_aligner("mfa", "en")
    assert run is False and "not installed" in note


def test_resolve_none_never_runs(mfa_ready):
    assert resolve_aligner("none", "en") == (False, None)

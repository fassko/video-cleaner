import wave

import numpy as np
import pytest

from app.models.schemas import Segment, Transcript, Word
from app.services.audio_analysis import AudioAnalysis, analyze_audio
from app.services.extra_detectors import detect_long_pauses

RATE = 16000


def _signal(parts, noise_db=-60.0, seed=0):
    """parts: [(seconds, 'speech'|'silence', level_db)] -> int16 samples with room tone."""
    rng = np.random.default_rng(seed)
    chunks = []
    for seconds, kind, level_db in parts:
        n = int(seconds * RATE)
        noise = rng.normal(0, 10 ** (noise_db / 20), n)
        if kind == "speech":
            t = np.arange(n) / RATE
            tone = np.sin(2 * np.pi * 220 * t) * np.sqrt(2) * 10 ** (level_db / 20)
            chunks.append(tone + noise)
        else:
            chunks.append(noise)
    return (np.clip(np.concatenate(chunks), -1, 1) * 32767).astype(np.int16)


def _write(tmp_path, samples):
    path = tmp_path / "audio.wav"
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(samples.tobytes())
    return path


def test_calibrates_floor_and_finds_silences(tmp_path):
    samples = _signal([
        (2.0, "speech", -20), (1.0, "silence", 0), (2.0, "speech", -20),
        (0.5, "silence", 0), (2.0, "speech", -20),
    ])
    a = analyze_audio(_write(tmp_path, samples))
    assert a is not None and a.reliable
    assert a.floor_db == pytest.approx(-60, abs=3)
    assert a.speech_db == pytest.approx(-20, abs=3)
    assert len(a.silences) == 2
    (s1, e1), (s2, e2) = a.silences
    assert s1 == pytest.approx(2.0, abs=0.05) and e1 == pytest.approx(3.0, abs=0.05)
    assert s2 == pytest.approx(5.0, abs=0.05) and e2 == pytest.approx(5.5, abs=0.05)


def test_threshold_follows_a_noisy_room(tmp_path):
    # Same shape, much louder room tone: a fixed -30 dB threshold would call
    # everything speech or everything silence; the calibrated one still works.
    samples = _signal([
        (2.0, "speech", -10), (1.0, "silence", 0), (2.0, "speech", -10),
    ], noise_db=-35)
    a = analyze_audio(_write(tmp_path, samples))
    assert a.reliable
    assert a.threshold_db == pytest.approx(-29, abs=3)
    assert len(a.silences) == 1


def test_low_dynamic_range_is_unreliable(tmp_path):
    # Speech barely above a loud background (music bed / noisy room).
    samples = _signal([
        (2.0, "speech", -42), (1.0, "silence", 0), (2.0, "speech", -42),
    ], noise_db=-40)
    a = analyze_audio(_write(tmp_path, samples))
    assert a is not None and a.reliable is False
    assert a.silences == []


def test_missing_file_returns_none(tmp_path):
    assert analyze_audio(tmp_path / "nope.wav") is None


# --- pause detection driven by measured silence -------------------------------

def _transcript(words):
    ws = [Word(text=t, start=s, end=e) for t, s, e in words]
    return Transcript(segments=[Segment(start=ws[0].start, end=ws[-1].end, text="", words=ws)])


def _analysis(silences, reliable=True):
    return AudioAnalysis(floor_db=-60, speech_db=-20, threshold_db=-54,
                         reliable=reliable, silences=silences)


def test_recovers_silence_hidden_inside_a_stretched_word():
    # Whisper says "so" runs 1.0–2.4, but it really ends at 1.3: the word gap
    # is only 0.1s, measured silence is 1.3–2.5.
    t = _transcript([("so", 1.0, 2.4), ("yeah", 2.5, 2.9)])
    assert detect_long_pauses(t, threshold=0.5, keep=0.2) == []
    edits = detect_long_pauses(t, threshold=0.5, keep=0.2, analysis=_analysis([(1.3, 2.5)]))
    # Usable region = silence ∩ [end of "so" core (1.0 + 0.7), start of "yeah" core (2.9 - 0.2)]
    # = 1.7–2.5; keeping 0.2 leaves 0.1 each side.
    assert len(edits) == 1
    assert edits[0].start == pytest.approx(1.8)
    assert edits[0].end == pytest.approx(2.4)


def test_sound_in_a_word_gap_is_not_cut():
    # 2s word gap, but a laugh/breath sits in the middle: two short silences.
    t = _transcript([("hello", 0.0, 0.5), ("world", 2.5, 3.0)])
    by_gap = detect_long_pauses(t, threshold=1.0, keep=0.4)
    assert len(by_gap) == 1
    by_energy = detect_long_pauses(t, threshold=1.0, keep=0.4,
                                   analysis=_analysis([(0.5, 1.2), (1.8, 2.5)]))
    assert by_energy == []  # each silent piece is only 0.7s


def test_quiet_word_inside_silence_is_protected():
    t = _transcript([("a", 0.0, 0.4), ("hmm", 1.5, 1.8), ("b", 3.0, 3.4)])
    edits = detect_long_pauses(t, threshold=0.5, keep=0.2,
                               analysis=_analysis([(0.4, 3.0)]))
    # Two pauses, one each side of "hmm"; its core (1.5–1.65 + min 0.1) stays.
    assert len(edits) == 2
    assert edits[0].end <= 1.5 + 0.15
    assert edits[1].start >= 1.8 - 0.15


def test_unreliable_analysis_falls_back_to_word_gaps():
    t = _transcript([("hello", 0.0, 0.5), ("world", 2.5, 3.0)])
    a = detect_long_pauses(t, threshold=1.0, keep=0.4)
    b = detect_long_pauses(t, threshold=1.0, keep=0.4, analysis=_analysis([], reliable=False))
    assert [(e.start, e.end) for e in a] == [(e.start, e.end) for e in b]


def test_short_click_does_not_split_silence_but_breath_does(tmp_path):
    samples = _signal([
        (2.0, "speech", -20),
        (0.8, "silence", 0), (0.05, "speech", -25), (0.8, "silence", 0),  # click
        (2.0, "speech", -20),
        (0.8, "silence", 0), (0.4, "speech", -30), (0.8, "silence", 0),  # breath
        (2.0, "speech", -20),
    ])
    a = analyze_audio(_write(tmp_path, samples))
    assert len(a.silences) == 3
    s, e = a.silences[0]
    assert e - s == pytest.approx(1.65, abs=0.08)

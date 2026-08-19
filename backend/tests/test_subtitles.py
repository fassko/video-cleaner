from app.models.schemas import Segment, Transcript
from app.services.subtitles import to_srt, to_vtt


def _sample_transcript():
    segments = [
        Segment(start=0.0, end=2.5, text="Hello there", words=[]),
        Segment(start=2.6, end=5.0, text="This is a test", words=[]),
    ]
    return Transcript(language="en", duration=5.0, segments=segments)


def test_srt_format():
    srt = to_srt(_sample_transcript())
    assert "1\n00:00:00,000 --> 00:00:02,500\nHello there" in srt
    assert "2\n00:00:02,600 --> 00:00:05,000\nThis is a test" in srt


def test_vtt_format():
    vtt = to_vtt(_sample_transcript())
    assert vtt.startswith("WEBVTT\n")
    assert "00:00:00.000 --> 00:00:02.500" in vtt
    assert "Hello there" in vtt


def test_empty_segments_are_skipped():
    segments = [Segment(start=0.0, end=1.0, text="  ", words=[])]
    transcript = Transcript(language="en", duration=1.0, segments=segments)
    assert to_srt(transcript) == "\n"
    assert to_vtt(transcript) == "WEBVTT\n"

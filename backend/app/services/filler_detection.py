"""Filler word detection over a normalized Transcript.

Operates only on the internal Transcript/Word schema, not on WhisperX objects,
so the transcription backend can be swapped without touching this module.
"""
from __future__ import annotations

import re
import uuid
from typing import List

from app.models.schemas import Edit, Transcript

_PUNCT_RE = re.compile(r"[^\w\s]")


def normalize_word(text: str) -> str:
    """Lowercase, strip surrounding whitespace, and strip punctuation for comparison."""
    return _PUNCT_RE.sub("", text.strip().lower())


def detect_fillers(transcript: Transcript, filler_words: List[str]) -> List[Edit]:
    """Scan every word in the transcript and flag exact matches against the filler dictionary.

    Only words with real alignment timestamps become removable edits — unaligned
    words are skipped since we cannot safely cut audio/video without a timestamp.
    """
    filler_set = {normalize_word(w) for w in filler_words}
    edits: List[Edit] = []

    for segment in transcript.segments:
        for word in segment.words:
            normalized = normalize_word(word.text)
            if normalized not in filler_set:
                continue
            if word.start is None or word.end is None or not word.aligned:
                continue
            edits.append(
                Edit(
                    id=f"edit_{uuid.uuid4().hex[:8]}",
                    type="filler",
                    text=word.text.strip(),
                    start=float(word.start),
                    end=float(word.end),
                    enabled=True,
                )
            )

    edits.sort(key=lambda e: e.start)
    return edits

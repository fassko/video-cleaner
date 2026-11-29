"""Internal normalized data structures shared across services.

These are the boundary types: transcription services produce a Transcript,
filler detection consumes a Transcript and produces Edits, the timeline
processor consumes Edits and produces keep-ranges, and the FFmpeg renderer
consumes only plain keep-ranges. No layer depends on WhisperX types directly.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class Word(BaseModel):
    text: str
    start: Optional[float] = None
    end: Optional[float] = None
    aligned: bool = True  # False if this word did not receive a real alignment timestamp


class Segment(BaseModel):
    start: float
    end: float
    text: str
    words: List[Word] = Field(default_factory=list)


class Transcript(BaseModel):
    language: Optional[str] = None
    duration: Optional[float] = None
    segments: List[Segment] = Field(default_factory=list)
    # Where word timestamps came from: "mfa" | "wav2vec2" (WhisperX) | "whisper" (decoder).
    alignment: Optional[str] = None
    # Human-readable note when the requested aligner wasn't used (e.g. MFA failed).
    alignment_note: Optional[str] = None


class Edit(BaseModel):
    id: str
    type: str = "filler"  # "filler" | "repeated_word" | "false_start" | "retake" | "long_pause" | "manual"
    text: str
    start: float
    end: float
    enabled: bool = True
    group_id: Optional[str] = None  # links the takes of one retake group


class EditsUpdateRequest(BaseModel):
    edits: List[Edit]


class TranscriptUpdateRequest(BaseModel):
    transcript: Transcript


class ProjectOut(BaseModel):
    id: str
    original_filename: str
    file_path: Optional[str] = None
    duration: Optional[float] = None
    status: str
    language: Optional[str] = None
    whisper_model: Optional[str] = None
    created_at: str
    updated_at: str
    export_path: Optional[str] = None
    error: Optional[str] = None

"""Helpers for the on-disk project layout and JSON persistence of transcript/edits."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional

from app.config import project_dir, settings
from app.models.schemas import Edit, Transcript
from app.services.audio_analysis import AudioAnalysis, analyze_audio

_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def sanitize_filename(filename: str) -> str:
    name = Path(filename).name  # strip any directory components
    name = _SAFE_RE.sub("_", name)
    return name or "upload"


def source_path(project_id: str, ext: str = ".mp4") -> Path:
    return project_dir(project_id) / f"source{ext}"


def audio_path(project_id: str) -> Path:
    return project_dir(project_id) / "audio.wav"


def audio_analysis_path(project_id: str) -> Path:
    return project_dir(project_id) / "audio_analysis.json"


def transcript_path(project_id: str) -> Path:
    return project_dir(project_id) / "transcript.json"


def edits_path(project_id: str) -> Path:
    return project_dir(project_id) / "edits.json"


def preview_path(project_id: str) -> Path:
    return project_dir(project_id) / "preview.mp4"


def find_source(project_id: str) -> Path | None:
    d = project_dir(project_id)
    matches = sorted(d.glob("source.*"))
    return matches[0] if matches else None


def save_transcript(project_id: str, transcript: Transcript) -> None:
    transcript_path(project_id).write_text(transcript.model_dump_json(indent=2))


def load_transcript(project_id: str) -> Transcript | None:
    p = transcript_path(project_id)
    if not p.exists():
        return None
    return Transcript.model_validate_json(p.read_text())


def save_edits(project_id: str, edits: List[Edit]) -> None:
    edits_path(project_id).write_text(
        json.dumps([e.model_dump() for e in edits], indent=2)
    )


def get_audio_analysis(project_id: str, refresh: bool = False) -> Optional[AudioAnalysis]:
    """Cached silence analysis of the project's extracted audio (None if disabled or unavailable)."""
    if not settings.SILENCE_DETECTION_ENABLED:
        return None
    cache = audio_analysis_path(project_id)
    if cache.exists() and not refresh:
        try:
            return AudioAnalysis.model_validate_json(cache.read_text())
        except ValueError:
            pass  # stale/corrupt cache: recompute below
    audio = audio_path(project_id)
    if not audio.exists():
        return None
    analysis = analyze_audio(audio)
    if analysis is not None:
        cache.write_text(analysis.model_dump_json())
    return analysis


def load_edits(project_id: str) -> List[Edit]:
    p = edits_path(project_id)
    if not p.exists():
        return []
    data = json.loads(p.read_text())
    return [Edit.model_validate(item) for item in data]

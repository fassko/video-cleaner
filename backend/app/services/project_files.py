"""Helpers for the on-disk project layout and JSON persistence of transcript/edits."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List

from app.config import project_dir
from app.models.schemas import Edit, Transcript

_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def sanitize_filename(filename: str) -> str:
    name = Path(filename).name  # strip any directory components
    name = _SAFE_RE.sub("_", name)
    return name or "upload"


def source_path(project_id: str, ext: str = ".mp4") -> Path:
    return project_dir(project_id) / f"source{ext}"


def audio_path(project_id: str) -> Path:
    return project_dir(project_id) / "audio.wav"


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


def load_edits(project_id: str) -> List[Edit]:
    p = edits_path(project_id)
    if not p.exists():
        return []
    data = json.loads(p.read_text())
    return [Edit.model_validate(item) for item in data]

from __future__ import annotations

import logging
import shutil
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from app.config import settings
from app.db import database as db
from app.models.schemas import Edit, EditsUpdateRequest, Transcript, TranscriptUpdateRequest
from app.services import ffmpeg, project_files as pf
from app.services.alignment import AlignmentError, align_with_mfa, mfa_status, resolve_aligner
from app.services.extra_detectors import detect_all_extras, detect_long_pauses
from app.services.filler_detection import detect_fillers
from app.services.jobs import run_job
from app.services.subtitles import to_srt, to_vtt
from app.services.timeline import compute_keep_ranges, kept_word_ranges, total_removed_duration
from app.services.transcription import TranscriptionError, get_backend

router = APIRouter(prefix="/api/projects", tags=["projects"])
system_router = APIRouter(prefix="/api/system", tags=["system"])
logger = logging.getLogger("video_cleaner.api")


@system_router.get("/capabilities")
def capabilities():
    return {"mfa": mfa_status(), "default_aligner": settings.ALIGNER}

_ACTIVE_JOB_STATUSES = {
    "extracting_audio", "transcribing", "aligning", "detecting_fillers", "exporting",
}


class CreateProjectRequest(BaseModel):
    name: str = "Untitled Project"


PausePreset = Literal["standard", "aggressive", "balanced", "sentimental", "documentary"]
AlignerChoice = Literal["auto", "mfa", "none"]


class TranscribeRequest(BaseModel):
    language: str | None = None
    model: str | None = None
    pause_preset: PausePreset | None = None
    aligner: AlignerChoice | None = None


class AlignRequest(BaseModel):
    pause_preset: PausePreset | None = None


class PausePresetRequest(BaseModel):
    pause_preset: PausePreset


class TimelineOptions(BaseModel):
    pad_before: float = settings.CUT_PADDING_BEFORE
    pad_after: float = settings.CUT_PADDING_AFTER
    merge_threshold: float = settings.CUT_MERGE_THRESHOLD
    fast_export: bool = settings.FAST_EXPORT_DEFAULT


def _project_or_404(project_id: str) -> dict:
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _serialize(project: dict) -> dict:
    out = dict(project)
    out["created_at"] = project["created_at"].isoformat()
    out["updated_at"] = project["updated_at"].isoformat()
    return out


@router.post("")
def create_project(payload: CreateProjectRequest):
    project_id = uuid.uuid4().hex[:12]
    row = db.create_project(project_id, payload.name)
    return _serialize(row)


@router.get("")
def list_projects():
    return [_serialize(p) for p in db.list_projects()]


@router.get("/{project_id}")
def get_project(project_id: str):
    return _serialize(_project_or_404(project_id))


@router.delete("/{project_id}")
def delete_project(project_id: str):
    project = _project_or_404(project_id)
    if project["status"] in _ACTIVE_JOB_STATUSES:
        raise HTTPException(
            status_code=409,
            detail="Cannot delete a project while a job is running on it.",
        )

    project_dir = Path(settings.DATA_DIRECTORY) / project_id
    shutil.rmtree(project_dir, ignore_errors=True)

    export_path = project.get("export_path")
    if export_path:
        Path(export_path).unlink(missing_ok=True)

    db.delete_project(project_id)
    return {"status": "deleted"}


@router.post("/{project_id}/video")
async def upload_video(project_id: str, file: UploadFile = File(...)):
    _project_or_404(project_id)

    safe_name = pf.sanitize_filename(file.filename or "upload.mp4")
    ext = Path(safe_name).suffix or ".mp4"
    dest = pf.source_path(project_id, ext)

    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    try:
        info = ffmpeg.probe(dest)
    except ffmpeg.FFmpegError as exc:
        db.update_project(project_id, status="failed", error=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not info["has_video"]:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded file has no video stream.")

    db.update_project(
        project_id,
        status="uploaded",
        original_filename=safe_name,
        file_path=str(dest),
        duration=info["duration"],
        error=None,
    )
    return _serialize(_project_or_404(project_id))


@router.post("/{project_id}/transcribe")
def transcribe(project_id: str, payload: TranscribeRequest = TranscribeRequest()):
    project = _project_or_404(project_id)
    source = pf.find_source(project_id)
    if not source:
        raise HTTPException(status_code=400, detail="No video uploaded for this project yet.")

    def job():
        db.update_project(project_id, status="extracting_audio", error=None)
        audio_out = pf.audio_path(project_id)
        try:
            ffmpeg.extract_audio(source, audio_out)
        except ffmpeg.FFmpegError as exc:
            raise RuntimeError(f"Audio extraction failed: {exc}") from exc

        db.update_project(project_id, status="transcribing")
        backend = get_backend()
        if payload.model:
            backend.model_name = payload.model
        if payload.language:
            backend.language = payload.language

        try:
            transcript: Transcript = backend.transcribe(audio_out)
        except TranscriptionError as exc:
            raise RuntimeError(str(exc)) from exc

        run_mfa, skip_note = resolve_aligner(payload.aligner, transcript.language)
        if run_mfa:
            db.update_project(project_id, status="aligning")
            transcript = _try_mfa(audio_out, transcript)
        elif skip_note:
            transcript.alignment_note = skip_note

        db.update_project(project_id, status="detecting_fillers")
        pf.save_transcript(project_id, transcript)
        analysis = pf.get_audio_analysis(project_id, refresh=True)
        pf.save_edits(project_id, _detect_edits(transcript, payload.pause_preset, analysis))

        db.update_project(
            project_id,
            status="ready",
            language=transcript.language,
            duration=transcript.duration or project.get("duration"),
        )

    run_job(project_id, job)
    return {"status": "started"}


def _try_mfa(audio: Path, transcript: Transcript) -> Transcript:
    """MFA can only improve timing: on failure keep the original, with a note."""
    try:
        return align_with_mfa(audio, transcript)
    except AlignmentError as exc:
        logger.warning("MFA alignment failed, keeping existing timing: %s", exc)
        transcript.alignment_note = f"MFA alignment failed, kept {transcript.alignment or 'Whisper'} timing: {exc}"
        return transcript


def _detect_edits(transcript: Transcript, pause_preset, analysis) -> list[Edit]:
    edits = detect_fillers(transcript, settings.FILLER_WORDS)
    edits += detect_all_extras(transcript, pause_preset=pause_preset, analysis=analysis)
    edits.sort(key=lambda e: e.start)
    return edits


@router.post("/{project_id}/align")
def align(project_id: str, payload: AlignRequest = AlignRequest()):
    """Re-time an existing transcript with MFA, then re-run detection.

    The transcript text (including user renames) is kept; only timing changes.
    Detected edits are rebuilt for the new timing, manual cuts are preserved.
    """
    project = _project_or_404(project_id)
    transcript = pf.load_transcript(project_id)
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript not available yet.")
    status = mfa_status()
    if not status["available"]:
        raise HTTPException(status_code=400, detail=status["reason"])
    if (transcript.language or "").lower() not in status["languages"]:
        raise HTTPException(
            status_code=400,
            detail=f"No MFA model installed for language '{transcript.language}'.",
        )
    audio = pf.audio_path(project_id)
    if not audio.exists():
        raise HTTPException(status_code=400, detail="Extracted audio is missing; re-transcribe the video.")

    def job():
        db.update_project(project_id, status="aligning", error=None)
        try:
            aligned = align_with_mfa(audio, transcript)
        except AlignmentError as exc:
            raise RuntimeError(f"MFA alignment failed: {exc}") from exc
        db.update_project(project_id, status="detecting_fillers")
        pf.save_transcript(project_id, aligned)
        manual = [e for e in pf.load_edits(project_id) if e.type == "manual"]
        edits = _detect_edits(aligned, payload.pause_preset, pf.get_audio_analysis(project_id))
        pf.save_edits(project_id, sorted(edits + manual, key=lambda e: e.start))
        db.update_project(project_id, status="ready", duration=project.get("duration"))

    # A failed re-align leaves the existing transcript intact, so the project stays usable.
    run_job(project_id, job, failure_status="ready")
    return {"status": "started"}


@router.get("/{project_id}/transcript")
def get_transcript(project_id: str):
    _project_or_404(project_id)
    transcript = pf.load_transcript(project_id)
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript not available yet.")
    edits = pf.load_edits(project_id)
    return {"transcript": transcript.model_dump(), "edits": [e.model_dump() for e in edits]}


@router.patch("/{project_id}/edits")
def update_edits(project_id: str, payload: EditsUpdateRequest):
    _project_or_404(project_id)
    pf.save_edits(project_id, payload.edits)
    return {"edits": [e.model_dump() for e in payload.edits]}


@router.post("/{project_id}/pauses")
def redetect_pauses(project_id: str, payload: PausePresetRequest):
    """Re-run pause detection with a different preset, replacing only the pause edits.

    Filler/repeat/false-start/manual edits — and their enabled state — are untouched.
    """
    _project_or_404(project_id)
    transcript = pf.load_transcript(project_id)
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript not available yet.")
    edits = [e for e in pf.load_edits(project_id) if e.type != "long_pause"]
    edits += detect_long_pauses(
        transcript, preset=payload.pause_preset, analysis=pf.get_audio_analysis(project_id)
    )
    edits.sort(key=lambda e: e.start)
    pf.save_edits(project_id, edits)
    return {"edits": [e.model_dump() for e in edits]}


@router.patch("/{project_id}/transcript")
def update_transcript(project_id: str, payload: TranscriptUpdateRequest):
    _project_or_404(project_id)
    if pf.load_transcript(project_id) is None:
        raise HTTPException(status_code=404, detail="Transcript not available yet.")
    pf.save_transcript(project_id, payload.transcript)
    return {"transcript": payload.transcript.model_dump()}


@router.get("/{project_id}/subtitles")
def get_subtitles(project_id: str, format: str = "srt"):
    _project_or_404(project_id)
    transcript = pf.load_transcript(project_id)
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript not available yet.")

    if format == "vtt":
        content = to_vtt(transcript)
        media_type = "text/vtt"
    elif format == "srt":
        content = to_srt(transcript)
        media_type = "application/x-subrip"
    else:
        raise HTTPException(status_code=400, detail="format must be 'srt' or 'vtt'.")

    return PlainTextResponse(content, media_type=media_type)


def _resolve_keep_ranges(project_id: str, project: dict, options: TimelineOptions):
    edits = pf.load_edits(project_id)
    duration = project.get("duration") or 0.0
    kept_words = kept_word_ranges(pf.load_transcript(project_id), edits)
    cut_ranges, keep_ranges = compute_keep_ranges(
        edits,
        duration,
        options.pad_before,
        options.pad_after,
        options.merge_threshold,
        kept_words=kept_words,
    )
    return edits, cut_ranges, keep_ranges


@router.post("/{project_id}/preview")
def preview(project_id: str, options: TimelineOptions = TimelineOptions()):
    project = _project_or_404(project_id)
    source = pf.find_source(project_id)
    if not source:
        raise HTTPException(status_code=400, detail="No video uploaded for this project.")

    _, cut_ranges, keep_ranges = _resolve_keep_ranges(project_id, project, options)
    out_path = pf.preview_path(project_id)

    try:
        ffmpeg.render_preview(source, out_path, keep_ranges)
    except ffmpeg.FFmpegError as exc:
        raise HTTPException(status_code=500, detail=f"Preview generation failed: {exc}") from exc

    return {
        "preview_path": str(out_path),
        "removed_seconds": total_removed_duration(cut_ranges),
        "cut_count": len(cut_ranges),
    }


@router.post("/{project_id}/export")
def export(project_id: str, options: TimelineOptions = TimelineOptions()):
    project = _project_or_404(project_id)
    source = pf.find_source(project_id)
    if not source:
        raise HTTPException(status_code=400, detail="No video uploaded for this project.")

    def job():
        db.update_project(project_id, status="exporting", error=None)
        _, cut_ranges, keep_ranges = _resolve_keep_ranges(project_id, project, options)

        export_name = f"{project_id}_{Path(project['original_filename']).stem}_cleaned.mp4"
        export_out = Path(settings.EXPORT_DIRECTORY) / export_name

        try:
            ffmpeg.render_with_keep_ranges(
                source, export_out, keep_ranges, fast_export=options.fast_export
            )
        except ffmpeg.FFmpegError as exc:
            raise RuntimeError(f"Export failed: {exc}") from exc

        db.update_project(project_id, status="completed", export_path=str(export_out))

    run_job(project_id, job)
    return {"status": "started"}

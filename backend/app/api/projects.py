from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from app.config import settings
from app.db import database as db
from app.models.schemas import Edit, EditsUpdateRequest, Transcript
from app.services import ffmpeg, project_files as pf
from app.services.extra_detectors import detect_all_extras
from app.services.filler_detection import detect_fillers
from app.services.jobs import run_job
from app.services.subtitles import to_srt, to_vtt
from app.services.timeline import compute_keep_ranges, total_removed_duration
from app.services.transcription import TranscriptionError, get_backend

router = APIRouter(prefix="/api/projects", tags=["projects"])

_ACTIVE_JOB_STATUSES = {
    "extracting_audio", "transcribing", "aligning", "detecting_fillers", "exporting",
}


class CreateProjectRequest(BaseModel):
    name: str = "Untitled Project"


class TranscribeRequest(BaseModel):
    language: str | None = None
    model: str | None = None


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

        db.update_project(project_id, status="detecting_fillers")
        pf.save_transcript(project_id, transcript)

        edits = detect_fillers(transcript, settings.FILLER_WORDS)
        edits += detect_all_extras(transcript)
        edits.sort(key=lambda e: e.start)
        pf.save_edits(project_id, edits)

        db.update_project(
            project_id,
            status="ready",
            language=transcript.language,
            duration=transcript.duration or project.get("duration"),
        )

    run_job(project_id, job)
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
    cut_ranges, keep_ranges = compute_keep_ranges(
        edits, duration, options.pad_before, options.pad_after, options.merge_threshold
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

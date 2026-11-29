from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import projects
from app.config import settings
from app.services.ffmpeg import ffmpeg_available

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("video_cleaner")

app = FastAPI(title="Video Cleaner", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(projects.router)
app.include_router(projects.system_router)

app.mount("/media/projects", StaticFiles(directory=settings.DATA_DIRECTORY), name="project-media")
app.mount("/media/exports", StaticFiles(directory=settings.EXPORT_DIRECTORY), name="export-media")


@app.on_event("startup")
def check_ffmpeg():
    if not ffmpeg_available():
        logger.warning(
            "FFmpeg/ffprobe not found on PATH. Install it with `brew install ffmpeg` "
            "before uploading or transcribing videos."
        )


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "ffmpeg_available": ffmpeg_available(),
        "whisper_model": settings.WHISPER_MODEL,
        "device": settings.DEVICE,
    }

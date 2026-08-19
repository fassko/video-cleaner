"""Central app configuration. All settings are overridable via environment variables."""
from __future__ import annotations

from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", env_file=".env", extra="ignore")

    # WhisperX / transcription
    TRANSCRIPTION_BACKEND: str = "whisperx"  # "whisperx" or "mlx"
    WHISPER_MODEL: str = "medium"
    DEVICE: str = "cpu"
    COMPUTE_TYPE: str = "int8"
    BATCH_SIZE: int = 8
    LANGUAGE: str | None = None  # None = auto-detect

    # MLX Whisper (Apple Silicon native backend, used when TRANSCRIPTION_BACKEND=mlx)
    MLX_MODEL: str = "mlx-community/whisper-medium-mlx"

    # Filler detection
    FILLER_WORDS: List[str] = [
        "um", "umm", "uh", "uhh", "erm", "er", "hmm",
    ]

    # Repeated-word detection
    REPEATED_WORD_DETECTION_ENABLED: bool = True
    # Max gap (seconds) between the end of one word and the start of its repeat
    # for it to still count as a stutter rather than a coincidental reuse.
    REPEATED_WORD_MAX_GAP: float = 0.5

    # False-start detection (short repeated phrase, restart pattern) — conservative,
    # disabled for removal by default since it is the most ambiguous category.
    FALSE_START_DETECTION_ENABLED: bool = True
    FALSE_START_DEFAULT_ENABLED: bool = False
    FALSE_START_MAX_PHRASE_WORDS: int = 4
    FALSE_START_MAX_GAP: float = 0.6

    # Long-pause detection — trims dead air longer than the threshold down to
    # a natural-sounding gap of LONG_PAUSE_KEEP seconds.
    LONG_PAUSE_DETECTION_ENABLED: bool = True
    LONG_PAUSE_THRESHOLD: float = 1.2
    LONG_PAUSE_KEEP: float = 0.4

    # Timeline / cut generation
    CUT_PADDING_BEFORE: float = 0.06
    CUT_PADDING_AFTER: float = 0.06
    CUT_MERGE_THRESHOLD: float = 0.05

    # Export
    FAST_EXPORT_DEFAULT: bool = False
    KEYFRAME_TOLERANCE: float = 0.08

    # Storage
    DATA_DIRECTORY: str = str(REPO_ROOT / "data" / "projects")
    EXPORT_DIRECTORY: str = str(REPO_ROOT / "data" / "exports")
    DATABASE_PATH: str = str(REPO_ROOT / "data" / "video_cleaner.db")

    # Server
    CORS_ORIGINS: List[str] = ["http://localhost:3000"]


settings = Settings()

Path(settings.DATA_DIRECTORY).mkdir(parents=True, exist_ok=True)
Path(settings.EXPORT_DIRECTORY).mkdir(parents=True, exist_ok=True)
Path(settings.DATABASE_PATH).parent.mkdir(parents=True, exist_ok=True)


def project_dir(project_id: str) -> Path:
    d = Path(settings.DATA_DIRECTORY) / project_id
    d.mkdir(parents=True, exist_ok=True)
    return d

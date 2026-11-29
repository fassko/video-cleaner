"""Central app configuration. All settings are overridable via environment variables."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List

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

    # Word-timing refinement after transcription.
    #   "auto": use Montreal Forced Aligner if installed and the language has a model
    #   "mfa":  always try MFA (falls back to Whisper timing, with a note, on failure)
    #   "none": keep the transcription backend's own timestamps
    # Install MFA with ./scripts/setup_mfa.sh.
    ALIGNER: str = "auto"
    MFA_COMMAND: str | None = None  # path to the `mfa` binary; auto-detected if unset
    # language code -> [acoustic model, pronunciation dictionary, optional G2P model].
    # The G2P model generates pronunciations for words missing from the dictionary
    # (product names, acronyms, numerals) — without it those words align poorly.
    MFA_MODELS: Dict[str, List[str]] = {"en": ["english_mfa", "english_mfa", "english_us_mfa"]}
    MFA_JOBS: int = 4
    MFA_TIMEOUT: float = 1800.0
    # Audio padding around each Whisper segment sent to MFA (capped at half the
    # gap to the neighbouring segment so no untranscribed speech leaks in).
    MFA_CHUNK_PAD: float = 0.4
    # An MFA word time further than this from Whisper's is treated as a
    # misalignment and Whisper's time is kept for that word.
    MFA_MAX_SHIFT: float = 1.0

    # Filler detection
    FILLER_WORDS: List[str] = [
        "um", "umm", "uh", "uhh", "erm", "er", "hmm", "ah", "mhm",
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
    # Character-level similarity (0–1) between the abandoned phrase and its restart.
    # 1.0 = exact repeats only; 0.8 also catches "I want to" -> "I wanted to".
    FALSE_START_SIMILARITY: float = 0.8

    # Whole-line retake detection: a sentence restated within RETAKE_WINDOW seconds
    # (same opening words, RETAKE_SIMILARITY of the shorter take's words matched).
    # Every take in a group is shown for review; the last take is the suggested
    # keeper. Disabled-for-removal by default like false starts.
    RETAKE_DETECTION_ENABLED: bool = True
    RETAKE_DEFAULT_ENABLED: bool = False
    RETAKE_WINDOW: float = 60.0
    RETAKE_SIMILARITY: float = 0.7
    RETAKE_MIN_WORDS: int = 3
    RETAKE_OPENER_WORDS: int = 2
    # Silence that ends a sentence even without punctuation.
    RETAKE_SENTENCE_GAP: float = 0.8
    # Up to this many words of chatter between two takes are cut along with the earlier take.
    RETAKE_MAX_BRIDGE_WORDS: int = 6
    # Takes with at most this many words between them are "near": a truncated,
    # abandoned first take may match. Farther apart, the line must be re-said in
    # full (similarity measured against the longer take), so referring back to an
    # earlier point isn't mistaken for a retake.
    RETAKE_NEAR_WORDS: int = 12

    # Long-pause detection — trims dead air longer than the threshold down to
    # a natural-sounding gap of LONG_PAUSE_KEEP seconds.
    LONG_PAUSE_DETECTION_ENABLED: bool = True
    LONG_PAUSE_THRESHOLD: float = 1.2
    LONG_PAUSE_KEEP: float = 0.4
    # Pause preset: "standard" uses LONG_PAUSE_THRESHOLD/KEEP above; "aggressive",
    # "balanced", "sentimental", "documentary" use tiered gap trimming (see
    # extra_detectors.PAUSE_PRESETS). Can be overridden per transcription request.
    PAUSE_PRESET: str = "standard"

    # Energy-based silence detection, calibrated per recording: threshold = noise
    # floor (10th percentile loudness) + SILENCE_THRESHOLD_ABOVE_FLOOR dB. When
    # speech isn't at least SILENCE_MIN_DYNAMIC_RANGE dB above the floor, energy is
    # untrustworthy and pause detection falls back to transcript word gaps.
    SILENCE_DETECTION_ENABLED: bool = True
    SILENCE_THRESHOLD_ABOVE_FLOOR: float = 6.0
    SILENCE_MIN_DYNAMIC_RANGE: float = 8.0
    SILENCE_MIN_DURATION: float = 0.14
    # Non-silent blips up to this long (keyboard/mouse clicks, pops) don't split a
    # silence. Breaths, laughs and untranscribed sounds are longer and are kept.
    SILENCE_BRIDGE_MAX: float = 0.15
    # Measured silence may extend into a word's timestamped tail/head (Whisper
    # often stretches words over pauses) but never into its protected core:
    # max(PAUSE_WORD_CORE_MIN, PAUSE_WORD_CORE_FRACTION * word duration).
    PAUSE_WORD_CORE_MIN: float = 0.1
    PAUSE_WORD_CORE_FRACTION: float = 0.5

    # Timeline / cut generation
    CUT_PADDING_BEFORE: float = 0.06
    CUT_PADDING_AFTER: float = 0.06
    CUT_MERGE_THRESHOLD: float = 0.05
    # Padding never eats into a word that is being kept: a cut stops at least this
    # far before a kept word's onset / after a kept word's end (onsets are fragile,
    # word tails decay, hence the asymmetry).
    KEPT_WORD_GUARD_BEFORE: float = 0.03
    KEPT_WORD_GUARD_AFTER: float = 0.05

    # Export
    FAST_EXPORT_DEFAULT: bool = False
    KEYFRAME_TOLERANCE: float = 0.08

    # Storage
    DATA_DIRECTORY: str = str(REPO_ROOT / "data" / "projects")
    EXPORT_DIRECTORY: str = str(REPO_ROOT / "data" / "exports")
    DATABASE_PATH: str = str(REPO_ROOT / "data" / "video_cleaner.db")

    # Server
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://localhost:3001",
        "http://localhost:3002",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3001",
        "http://127.0.0.1:3002",
    ]


settings = Settings()

Path(settings.DATA_DIRECTORY).mkdir(parents=True, exist_ok=True)
Path(settings.EXPORT_DIRECTORY).mkdir(parents=True, exist_ok=True)
Path(settings.DATABASE_PATH).parent.mkdir(parents=True, exist_ok=True)


def project_dir(project_id: str) -> Path:
    d = Path(settings.DATA_DIRECTORY) / project_id
    d.mkdir(parents=True, exist_ok=True)
    return d

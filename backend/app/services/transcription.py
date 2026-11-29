"""Transcription backend abstraction.

`TranscriptionBackend` is the interface the rest of the app depends on. It
returns the internal `Transcript` schema, never raw WhisperX objects — that
keeps the door open to swap in MLX Whisper (or anything else) later without
touching filler detection, the timeline processor, or the API layer.
"""
from __future__ import annotations

import gc
import logging
from pathlib import Path
from typing import Protocol

from app.config import settings
from app.models.schemas import Segment, Transcript, Word

logger = logging.getLogger("video_cleaner.transcription")


class TranscriptionError(RuntimeError):
    pass


class TranscriptionBackend(Protocol):
    def transcribe(self, audio_path: Path) -> Transcript: ...


class WhisperXBackend:
    """WhisperX-based backend: transcribe -> detect language -> forced alignment."""

    def __init__(
        self,
        model_name: str = settings.WHISPER_MODEL,
        device: str = settings.DEVICE,
        compute_type: str = settings.COMPUTE_TYPE,
        batch_size: int = settings.BATCH_SIZE,
        language: str | None = settings.LANGUAGE,
    ):
        self.model_name = model_name
        self.device = device
        self.compute_type = compute_type
        self.batch_size = batch_size
        self.language = language

    def transcribe(self, audio_path: Path) -> Transcript:
        try:
            import whisperx
        except ImportError as exc:
            raise TranscriptionError(
                "WhisperX is not installed. Run ./scripts/setup.sh to install dependencies."
            ) from exc

        try:
            model = whisperx.load_model(
                self.model_name, device=self.device, compute_type=self.compute_type
            )
        except Exception as exc:
            logger.exception("Failed to load WhisperX model")
            raise TranscriptionError(f"Failed to load WhisperX model '{self.model_name}': {exc}") from exc

        try:
            audio = whisperx.load_audio(str(audio_path))
            result = model.transcribe(
                audio, batch_size=self.batch_size, language=self.language
            )
        except Exception as exc:
            logger.exception("WhisperX transcription failed")
            raise TranscriptionError(f"Transcription failed: {exc}") from exc
        finally:
            del model
            gc.collect()

        detected_language = result.get("language", self.language or "en")

        try:
            align_model, metadata = whisperx.load_align_model(
                language_code=detected_language, device=self.device
            )
            aligned = whisperx.align(
                result["segments"], align_model, metadata, audio, self.device,
                return_char_alignments=False,
            )
        except Exception as exc:
            logger.warning("Forced alignment failed, falling back to segment-level timestamps: %s", exc)
            transcript = _normalize_raw_result(result, detected_language)
            transcript.alignment = "whisper"
            transcript.alignment_note = f"wav2vec2 alignment failed: {exc}"
            return transcript
        finally:
            gc.collect()

        transcript = _normalize_raw_result(aligned, detected_language)
        transcript.alignment = "wav2vec2"
        return transcript


class MLXWhisperBackend:
    """Apple Silicon native backend using MLX Whisper (mlx-whisper package).

    Runs on the Neural Engine/GPU via MLX instead of CPU-only PyTorch, so it's
    typically much faster on M-series Macs. Word-level timestamps come
    straight from Whisper's own decoder (`word_timestamps=True`) rather than a
    separate wav2vec2 forced-alignment pass — slightly less precise than
    WhisperX's alignment, but self-contained and fast.
    """

    def __init__(
        self,
        model_name: str = settings.MLX_MODEL,
        language: str | None = settings.LANGUAGE,
        **_ignored,
    ):
        self.model_name = model_name
        self.language = language

    def transcribe(self, audio_path: Path) -> Transcript:
        try:
            import mlx_whisper
        except ImportError as exc:
            raise TranscriptionError(
                "mlx-whisper is not installed. Install it with `pip install mlx-whisper` "
                "(Apple Silicon only) or set TRANSCRIPTION_BACKEND=whisperx."
            ) from exc

        try:
            result = mlx_whisper.transcribe(
                str(audio_path),
                path_or_hf_repo=self.model_name,
                word_timestamps=True,
                language=self.language,
            )
        except Exception as exc:
            logger.exception("MLX Whisper transcription failed")
            raise TranscriptionError(f"MLX Whisper transcription failed: {exc}") from exc

        detected_language = result.get("language", self.language or "en")
        transcript = _normalize_raw_result(result, detected_language)
        transcript.alignment = "whisper"
        return transcript


def _normalize_raw_result(raw_result: dict, language: str) -> Transcript:
    """Shared normalization for any backend returning whisper-shaped segments/words."""
    segments = []
    max_end = 0.0
    for seg in raw_result.get("segments", []):
        words = []
        for w in seg.get("words", []) or []:
            start = w.get("start")
            end = w.get("end")
            aligned = start is not None and end is not None
            words.append(
                Word(
                    text=w.get("word", w.get("text", "")),
                    start=start,
                    end=end,
                    aligned=aligned,
                )
            )
            if end:
                max_end = max(max_end, end)

        seg_start = seg.get("start", 0.0) or 0.0
        seg_end = seg.get("end", seg_start) or seg_start
        max_end = max(max_end, seg_end)
        segments.append(
            Segment(start=seg_start, end=seg_end, text=seg.get("text", "").strip(), words=words)
        )

    return Transcript(language=language, duration=max_end or None, segments=segments)


def get_backend() -> TranscriptionBackend:
    """Factory: picks the transcription backend based on settings.TRANSCRIPTION_BACKEND."""
    if settings.TRANSCRIPTION_BACKEND == "mlx":
        return MLXWhisperBackend()
    return WhisperXBackend()

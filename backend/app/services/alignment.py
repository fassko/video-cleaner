"""Word-timing refinement with Montreal Forced Aligner (MFA).

Transcription gives us the words; MFA re-times them against the audio with an
acoustic model (~10–20 ms precision). Like every other stage it consumes and
returns the internal `Transcript`, so detectors/timeline/UI don't care which
aligner ran.

Design choices (lessons from the cut-video skill, which aligned the whole file
as one utterance and saw 1–6 s drift on long, retake-heavy footage):

* Align **per Whisper segment**, each a short utterance with a little padding,
  so an error can't drift across the whole recording.
* Map MFA's words back onto ours by sequence matching (MFA lowercases, strips
  punctuation, may split hyphenated words or mark unknown words `<unk>`).
* Sanity-check every word: a time more than MFA_MAX_SHIFT away from Whisper's
  is a misalignment, and Whisper's time is kept for that word.
* Any failure falls back to the existing timestamps — MFA can only improve a
  transcript, never break the pipeline.

MFA is installed into its own conda env (./scripts/setup_mfa.sh) and run as a
subprocess, because it is conda-only and can't live in the backend's venv.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.config import settings
from app.models.schemas import Transcript, Word
from app.services.audio_analysis import _read_mono_wav

logger = logging.getLogger("video_cleaner.alignment")

_CONDA_ROOTS = [
    "~/miniforge3", "~/mambaforge", "~/miniconda3", "~/anaconda3",
    "/opt/homebrew/Caskroom/miniforge/base", "/usr/local/Caskroom/miniforge/base",
]
# Word labels MFA emits for non-speech; never mapped onto transcript words.
_NON_WORDS = {"", "<eps>", "sil", "sp", "spn"}
_TOKEN_RE = re.compile(r"[^\w'\-]+")


class AlignmentError(RuntimeError):
    pass


# --- discovery ---------------------------------------------------------------

def find_mfa() -> Optional[str]:
    if settings.MFA_COMMAND:
        return settings.MFA_COMMAND if Path(settings.MFA_COMMAND).exists() else None
    on_path = shutil.which("mfa")
    if on_path:
        return on_path
    for root in _CONDA_ROOTS:
        candidate = Path(root).expanduser() / "envs" / "mfa" / "bin" / "mfa"
        if candidate.exists():
            return str(candidate)
    return None


def _mfa_root() -> Path:
    return Path(os.environ.get("MFA_ROOT_DIR", "~/Documents/MFA")).expanduser()


def _model_installed(kind: str, name: str) -> bool:
    folder = _mfa_root() / "pretrained_models" / kind
    return folder.exists() and any(p.stem == name for p in folder.iterdir())


@dataclass
class MFAModels:
    acoustic: str
    dictionary: str
    g2p: Optional[str] = None  # only used if downloaded


def models_for(language: Optional[str]) -> Optional[MFAModels]:
    names = settings.MFA_MODELS.get((language or "").lower())
    if not names or len(names) < 2:
        return None
    g2p = names[2] if len(names) > 2 and _model_installed("g2p", names[2]) else None
    return MFAModels(acoustic=names[0], dictionary=names[1], g2p=g2p)


@lru_cache(maxsize=1)
def _mfa_version(command: str) -> Optional[str]:
    try:
        out = subprocess.run(
            [command, "version"], capture_output=True, text=True, timeout=60,
            env=_mfa_env(command),
        )
        return out.stdout.strip() or None
    except Exception:
        return None


def mfa_status() -> Dict:
    """What the UI needs to offer MFA: is it installed, and for which languages."""
    command = find_mfa()
    if not command:
        return {
            "available": False,
            "reason": "Montreal Forced Aligner is not installed. Run ./scripts/setup_mfa.sh.",
            "languages": [],
        }
    languages = [
        lang for lang, names in settings.MFA_MODELS.items()
        if len(names) >= 2
        and _model_installed("acoustic", names[0])
        and _model_installed("dictionary", names[1])
    ]
    if not languages:
        return {
            "available": False,
            "reason": "MFA is installed but no models are downloaded. Re-run ./scripts/setup_mfa.sh.",
            "languages": [],
            "version": _mfa_version(command),
        }
    return {"available": True, "reason": None, "languages": languages, "version": _mfa_version(command)}


def resolve_aligner(choice: Optional[str], language: Optional[str]) -> Tuple[bool, Optional[str]]:
    """Should MFA run? Returns (run_mfa, note_if_skipped_but_requested)."""
    choice = (choice or settings.ALIGNER).lower()
    if choice == "none":
        return False, None
    status = mfa_status()
    usable = status["available"] and (language or "").lower() in status["languages"]
    if usable:
        return True, None
    if choice == "mfa":
        reason = status["reason"] or f"no MFA model configured for language '{language}'"
        return False, f"MFA not used: {reason}"
    return False, None  # auto: silently skip


# --- corpus preparation ------------------------------------------------------

@dataclass
class _Utterance:
    name: str
    offset: float  # absolute time of the chunk's first sample
    words: List[Word]  # transcript words in this chunk, in order


def _segment_bounds(transcript: Transcript) -> List[Tuple[float, float]]:
    bounds = []
    for seg in transcript.segments:
        timed = [w for w in seg.words if w.start is not None and w.end is not None]
        start = min([seg.start] + [w.start for w in timed])  # type: ignore[list-item]
        end = max([seg.end] + [w.end for w in timed])  # type: ignore[list-item]
        bounds.append((start, end))
    return bounds


def _write_wav(path: Path, samples, rate: int) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(samples.tobytes())


def _build_corpus(audio_path: Path, transcript: Transcript, corpus: Path) -> List[_Utterance]:
    samples, rate = _read_mono_wav(audio_path)
    total = len(samples) / rate
    bounds = _segment_bounds(transcript)
    speaker_dir = corpus / "speaker"
    speaker_dir.mkdir(parents=True)

    utterances: List[_Utterance] = []
    for i, seg in enumerate(transcript.segments):
        if not seg.words:
            continue
        start, end = bounds[i]
        prev_end = bounds[i - 1][1] if i > 0 else 0.0
        next_start = bounds[i + 1][0] if i + 1 < len(bounds) else total
        pad_before = max(0.0, min(settings.MFA_CHUNK_PAD, (start - prev_end) / 2))
        pad_after = max(0.0, min(settings.MFA_CHUNK_PAD, (next_start - end) / 2))
        chunk_start = max(0.0, start - pad_before)
        chunk_end = min(total, end + pad_after)
        if chunk_end - chunk_start < 0.1:
            continue

        name = f"utt_{i:05d}"
        _write_wav(
            speaker_dir / f"{name}.wav",
            samples[int(chunk_start * rate): int(chunk_end * rate)],
            rate,
        )
        (speaker_dir / f"{name}.lab").write_text(" ".join(w.text.strip() for w in seg.words))
        utterances.append(_Utterance(name=name, offset=chunk_start, words=seg.words))
    return utterances


# --- running MFA -------------------------------------------------------------

def _mfa_env(command: str) -> Dict[str, str]:
    env = dict(os.environ)
    # MFA shells out to helper binaries that live next to it in the conda env.
    env["PATH"] = f"{Path(command).parent}{os.pathsep}{env.get('PATH', '')}"
    return env


def _run_mfa(command: str, corpus: Path, out: Path, temp: Path, models: MFAModels) -> None:
    cmd = [
        command, "align", str(corpus), models.dictionary, models.acoustic, str(out),
        "--output_format", "json",
        "--clean", "--final_clean",
        "--single_speaker",
        "--temporary_directory", str(temp),
        "-j", str(settings.MFA_JOBS),
    ]
    if models.g2p:
        cmd += ["--g2p_model_path", models.g2p]
    logger.info("Running MFA: %s", " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=settings.MFA_TIMEOUT, env=_mfa_env(command)
        )
    except subprocess.TimeoutExpired as exc:
        raise AlignmentError(f"MFA timed out after {settings.MFA_TIMEOUT:.0f}s") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-8:]
        raise AlignmentError("MFA failed: " + " | ".join(tail))


def _read_mfa_words(path: Path) -> List[Tuple[float, float, str]]:
    data = json.loads(path.read_text())
    entries = data.get("tiers", {}).get("words", {}).get("entries", [])
    return [
        (float(s), float(e), str(label).lower())
        for s, e, label in entries
        if str(label).lower() not in _NON_WORDS
    ]


# --- mapping MFA words back onto transcript words ----------------------------

def _token(text: str) -> str:
    return _TOKEN_RE.sub("", text.strip().lower()).strip("-'")


def map_words(
    words: List[Word], mfa_words: List[Tuple[float, float, str]], offset: float
) -> Dict[int, Tuple[float, float]]:
    """Index into `words` -> absolute (start, end) from MFA, for confidently matched words.

    Equal runs map 1:1. A replaced run of equal length maps positionally (covers
    `<unk>` and small normalization differences); one transcript word replaced
    by several MFA words (hyphen splits) takes their combined span. Anything
    else stays unmatched and keeps its original timing.
    """
    ours = [_token(w.text) for w in words]
    theirs = [label for _, _, label in mfa_words]
    result: Dict[int, Tuple[float, float]] = {}
    matcher = SequenceMatcher(None, ours, theirs, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                s, e, _ = mfa_words[j1 + k]
                result[i1 + k] = (offset + s, offset + e)
        elif op == "replace" and i2 - i1 == 1:
            result[i1] = (offset + mfa_words[j1][0], offset + mfa_words[j2 - 1][1])
    return result


def apply_alignment(
    transcript: Transcript,
    timings: Dict[int, Tuple[float, float]],
    max_shift: float = settings.MFA_MAX_SHIFT,
) -> Tuple[Transcript, int, int]:
    """Return a re-timed copy plus (words re-timed, words total).

    `timings` is keyed by the word's flat index across all segments.
    """
    new = transcript.model_copy(deep=True)
    retimed = total = 0
    flat_index = 0
    for seg in new.segments:
        for w in seg.words:
            total += 1
            timing = timings.get(flat_index)
            flat_index += 1
            if timing is None:
                continue
            start, end = timing
            if end <= start:
                continue
            if w.start is not None and abs(start - w.start) > max_shift:
                continue  # misalignment guard
            w.start, w.end, w.aligned = round(start, 3), round(end, 3), True
            retimed += 1
        timed = [w for w in seg.words if w.start is not None and w.end is not None]
        if timed:
            seg.start = min(seg.start, timed[0].start)  # type: ignore[type-var]
            seg.end = max(seg.end, timed[-1].end)  # type: ignore[type-var]
    return new, retimed, total


# --- entry point -------------------------------------------------------------

def align_with_mfa(audio_path: Path, transcript: Transcript) -> Transcript:
    """Re-time `transcript` with MFA. Raises AlignmentError on failure."""
    command = find_mfa()
    if not command:
        raise AlignmentError("MFA is not installed")
    models = models_for(transcript.language)
    if not models:
        raise AlignmentError(f"no MFA model configured for language '{transcript.language}'")

    with tempfile.TemporaryDirectory(prefix="mfa_") as tmp:
        tmp_path = Path(tmp)
        corpus, out, temp = tmp_path / "corpus", tmp_path / "aligned", tmp_path / "work"
        utterances = _build_corpus(audio_path, transcript, corpus)
        if not utterances:
            raise AlignmentError("nothing to align")
        _run_mfa(command, corpus, out, temp, models)

        # Flat index of each segment's first word, to key timings globally.
        first_index: Dict[int, int] = {}
        flat = 0
        for seg in transcript.segments:
            first_index[id(seg.words)] = flat
            flat += len(seg.words)

        timings: Dict[int, Tuple[float, float]] = {}
        missing = 0
        for utt in utterances:
            result_file = next(out.rglob(f"{utt.name}.json"), None)
            if result_file is None:
                missing += 1  # MFA couldn't align this utterance; keep its timing
                continue
            base = first_index[id(utt.words)]
            for k, timing in map_words(utt.words, _read_mfa_words(result_file), utt.offset).items():
                timings[base + k] = timing

    aligned, retimed, total = apply_alignment(transcript, timings)
    if total and retimed / total < 0.5:
        raise AlignmentError(
            f"MFA matched only {retimed}/{total} words ({missing} utterances unaligned)"
        )
    aligned.alignment = "mfa"
    aligned.alignment_note = (
        f"MFA re-timed {retimed}/{total} words"
        + (f"; {missing} segments kept Whisper timing" if missing else "")
    )
    logger.info(aligned.alignment_note)
    return aligned

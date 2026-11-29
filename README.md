# Video Cleaner

A fully local alternative to Descript/Gling for talking-head videos: transcribe with
WhisperX, detect filler words, review them in the browser, and export a cleaned video
with those sections physically removed — all on your own Mac.

**Nothing leaves your machine.** Video, audio, transcripts, and metadata are read,
processed, and stored entirely on local disk. There are no cloud API calls anywhere
in the pipeline.

## Screenshots

_(placeholder — add screenshots of the upload screen, transcript review, and export
here once you've run the app)_

## How it works

1. Upload a video in the browser (drag-and-drop).
2. The backend extracts audio with FFmpeg.
3. WhisperX (or MLX Whisper on Apple Silicon) transcribes the audio locally and
   produces word-level timestamps.
   Optionally, [Montreal Forced Aligner](https://montreal-forced-aligner.readthedocs.io/)
   then re-times every word against the audio (~10–20 ms precision) — see
   "Precise word timing" below.
4. Several detectors run over the transcript: filler words (`um`, `uh`, `erm`, …),
   immediate repeated words ("we we should"), conservative false-start phrase
   restarts (including near-repeats like "I want to — I wanted to"), whole-line
   retakes (a sentence said again within a minute — pick which take to keep in
   the Retakes panel; the last take is suggested, nothing is cut until you choose), and long
   pauses (dead air trimmed down to a natural gap). Pauses come from the audio
   itself: silence is measured against each recording's own noise floor (+6 dB),
   so breaths and laughs in a gap are kept and silence Whisper folded into a
   stretched word is still found. If speech isn't clearly louder than the
   background, it falls back to the gaps between transcribed words. The **Pauses** preset
   (Standard / Aggressive / Balanced / Sentimental / Documentary) controls how
   tightly dead air is trimmed and can be changed after transcription without
   touching your other edits. Cut padding never eats into a word you're keeping.
5. The transcript is shown with every detected edit highlighted; click a word to
   toggle it, or click-and-drag across any span of words to mark an arbitrary
   manual cut — useful for anything the detectors miss.
6. Preview a low-quality cut, or export the final cleaned video with FFmpeg.
   "Fast export" stream-copies segments that land on a keyframe instead of
   re-encoding them, falling back automatically if that doesn't splice cleanly.
7. Download the transcript as `.srt`/`.vtt` subtitles at any point.
8. The original video file is never modified — a new file is written to `data/exports/`.

## Precise word timing (optional)

Whisper's word timestamps are often tens of milliseconds off, which is enough to
clip the start of a word or leave a breath behind after a cut. Montreal Forced
Aligner (MFA) re-times every word against the audio with an acoustic model.

```bash
make setup-mfa        # or ./scripts/setup_mfa.sh — installs Miniforge + a conda env "mfa"
```

MFA is conda-only, so it lives in its own env, not the backend venv. The backend
finds it automatically, and the UI shows **MFA ready** next to **Word timing**:

- **Auto** (default): use MFA when installed and the language has a model (English).
- **MFA (precise)**: always try MFA, and say why in the UI if it couldn't run.
- **Whisper only**: skip it.

Existing projects show which timing they use (a badge above the transcript). If
MFA is available you can click **Re-align with MFA**. Your word renames and
manual cuts are kept, and detected edits are re-detected for the new timing.

How it's used: each Whisper segment is aligned as its own short utterance, so
errors can't drift across a long recording. Words missing from the dictionary
(product names, acronyms, numerals) get pronunciations from MFA's G2P model.
Any word MFA moves by more than 1 s keeps its Whisper time, and if MFA fails the
original timing is kept. Settings: `ALIGNER`, `MFA_COMMAND`, `MFA_MODELS`,
`MFA_MAX_SHIFT` in `backend/app/config.py`.

## Architecture

```
Transcription (WhisperX or MLX Whisper)
      ↓
Optional word re-timing (Montreal Forced Aligner, per segment)
      ↓
Normalized transcript (Transcript / Segment / Word — backend-agnostic)
      ↓
Edit detectors (filler words, repeated words, false starts, long pauses — each
independent, each producing Edit objects; manual drag-selection in the UI adds
more of the same Edit type)
      ↓
Edit decisions (enabled/disabled Edit objects, editable in the UI)
      ↓
Timeline processor (padding, clamping, merging → keep-ranges)
      ↓
FFmpeg renderer (cuts video/audio to the keep-ranges, re-encodes, concatenates;
optionally stream-copies keyframe-aligned segments in fast-export mode)
```

Each layer only depends on plain internal types (`app/models/schemas.py`), never on
WhisperX response objects or FFmpeg command strings directly. This means the
transcription backend can be swapped (WhisperX ↔ MLX Whisper, set via
`TRANSCRIPTION_BACKEND`) without touching detection, the timeline processor, or the
API, and new detectors can be added without touching FFmpeg or the UI.

```
video-cleaner/
  backend/
    app/
      main.py                  FastAPI app, CORS, static file mounts
      api/projects.py          All REST endpoints
      services/
        transcription.py       WhisperX + MLX Whisper backends behind a swappable interface
        filler_detection.py     Dictionary-based filler word detection
        extra_detectors.py      Repeated-word, false-start, long-pause detectors
        retake_detection.py     Whole-line retake grouping (sentence split + fuzzy match)
        audio_analysis.py       Noise-floor-calibrated silence detection (numpy)
        alignment.py            Optional Montreal Forced Aligner word re-timing
        subtitles.py            SRT/VTT generation from the normalized transcript
        timeline.py             Padding / merging / keep-range computation
        ffmpeg.py               All ffmpeg/ffprobe shell invocations, keyframe probing
        jobs.py                 Background thread runner for long jobs
        project_files.py        On-disk project layout helpers
      models/schemas.py         Internal Transcript/Edit/Project types
      db/database.py            SQLite project metadata
    tests/                      Unit tests for detectors, timeline math, subtitles
    requirements.txt
  frontend/
    app/page.tsx                Main UI (upload, transcript, edits, preview, export)
    components/                 Uploader, TranscriptView (click + drag-select), EditsList
    lib/                        API client, types, formatting helpers
  data/
    projects/<id>/              source video, audio.wav, transcript.json, edits.json, preview.mp4
    exports/                    final cleaned videos
  scripts/setup.sh, start.sh
```

## Prerequisites

- macOS (Apple Silicon recommended)
- [Homebrew](https://brew.sh/)
- Python 3.12+
- Node.js 18+
- FFmpeg

## macOS setup

```bash
brew install ffmpeg
brew install python@3.12   # if you don't already have 3.12+
```

## Installation

```bash
git clone <repo-url>
cd video-cleaner
./scripts/setup.sh
```

`setup.sh` will:

- create a Python virtualenv at `backend/venv`
- install backend dependencies (FastAPI, WhisperX, torch, etc. — this step downloads
  PyTorch and can take several minutes on first run)
- install frontend dependencies (`npm install`)
- check for FFmpeg and print `brew install ffmpeg` instructions if missing
- create `data/projects` and `data/exports`

## Running the app

```bash
./scripts/start.sh
```

or:

```bash
make setup
make dev
```

This starts the backend at `http://localhost:8000` and the frontend at
`http://localhost:3000`. Open the frontend URL in your browser.

## Running your first transcription

1. Open `http://localhost:3000`.
2. Drag a talking-head video (MP4/MOV) onto the drop zone, or click to browse.
3. The app creates a project, uploads the video, extracts audio, and starts WhisperX
   transcription automatically. Status updates every ~1.5s.
4. Once the status is `Ready`, the transcript appears with detected edits highlighted
   (amber/red for fillers, purple for repeated words/manual cuts, a "⏸ 1.2s" chip
   between words for long pauses). Click any highlighted word — or use the "Detected
   edits" list — to toggle whether it gets removed.
5. To add a cut the detectors missed, click-and-drag across any span of words in the
   transcript. It's added to the edit list as a "manual" edit with a ✕ to remove it
   entirely.
6. Click **Preview** for a fast, low-quality cut, or **Export Video** for the final
   render. Check "Fast export" first if you want ffmpeg to try stream-copying
   keyframe-aligned segments instead of always re-encoding. The export path is shown
   in the UI when it completes and written to `data/exports/`.
7. Use "Download .srt" / "Download .vtt" any time after transcription to get
   subtitles for the (unedited) transcript.

## Configuration

All settings live in `backend/app/config.py` and can be overridden via environment
variables (or a `backend/.env` file):

| Variable | Default | Purpose |
|---|---|---|
| `TRANSCRIPTION_BACKEND` | `whisperx` | `whisperx` or `mlx` — see [MLX Whisper backend](#mlx-whisper-backend-apple-silicon) below |
| `WHISPER_MODEL` | `medium` | WhisperX model size (`tiny`, `base`, `small`, `medium`, `large-v2`, …) |
| `DEVICE` | `cpu` | Inference device (`cpu` on Apple Silicon; WhisperX does not use MPS/CUDA on Mac) |
| `COMPUTE_TYPE` | `int8` | CTranslate2 compute type — `int8` is the sensible macOS-compatible default |
| `BATCH_SIZE` | `8` | Transcription batch size |
| `LANGUAGE` | _(auto-detect)_ | Force a language code, e.g. `en` |
| `MLX_MODEL` | `mlx-community/whisper-medium-mlx` | Model repo used when `TRANSCRIPTION_BACKEND=mlx` |
| `FILLER_WORDS` | `um, umm, uh, uhh, erm, er, hmm` | Filler dictionary |
| `REPEATED_WORD_DETECTION_ENABLED` | `true` | Detect immediate single-word repeats ("we we should") |
| `REPEATED_WORD_MAX_GAP` | `0.5` | Max seconds between a word and its repeat to still count as a stutter |
| `FALSE_START_DETECTION_ENABLED` | `true` | Detect short repeated-phrase restarts |
| `FALSE_START_DEFAULT_ENABLED` | `false` | Whether false-start edits start pre-selected for removal (off by default — most ambiguous category) |
| `FALSE_START_MAX_PHRASE_WORDS` | `4` | Longest phrase length checked for a restart pattern |
| `FALSE_START_MAX_GAP` | `0.6` | Max seconds between the phrase and its restart |
| `LONG_PAUSE_DETECTION_ENABLED` | `true` | Detect and trim dead air |
| `LONG_PAUSE_THRESHOLD` | `1.2` | Minimum silence (seconds) between words to flag as a long pause |
| `LONG_PAUSE_KEEP` | `0.4` | Seconds of natural-sounding pause left in place after trimming |
| `CUT_PADDING_BEFORE` / `CUT_PADDING_AFTER` | `0.06` | Seconds of padding around each cut |
| `CUT_MERGE_THRESHOLD` | `0.05` | Merge cuts separated by less than this many seconds |
| `FAST_EXPORT_DEFAULT` | `false` | Default state of the "Fast export" checkbox |
| `KEYFRAME_TOLERANCE` | `0.08` | How close a cut boundary must be to a real keyframe to qualify for stream copy in fast-export mode |
| `DATA_DIRECTORY` | `data/projects` | Where per-project files are stored |
| `EXPORT_DIRECTORY` | `data/exports` | Where finished exports are written |

## Whisper model selection & performance notes

- On Apple Silicon, WhisperX runs on **CPU** with `int8` compute type by default —
  there is no CUDA, and WhisperX's PyTorch backend does not currently accelerate on
  the Apple Neural Engine/MPS in a way this app relies on.
- `medium` is a reasonable default balance of accuracy and speed for CPU-only
  transcription. For faster iteration, try `small` or `base`; for best accuracy on
  longer recordings, try `large-v2` (noticeably slower on CPU).
- Forced alignment (word-level timestamps) adds additional CPU time on top of
  transcription. Total processing time for a 10-minute clip on CPU can range from a
  few minutes (`small`) to significantly longer (`large-v2`).
- The transcription backend is isolated behind `app/services/transcription.py`'s
  `TranscriptionBackend` interface specifically so it can be swapped for an
  Apple-Silicon-optimized implementation without touching detection, the timeline
  processor, or the API layer — see the next section.

### MLX Whisper backend (Apple Silicon)

Set `TRANSCRIPTION_BACKEND=mlx` to run transcription natively on the Neural
Engine/GPU via [MLX](https://github.com/ml-explore/mlx) instead of CPU-only
PyTorch — typically much faster on M-series Macs. Install it with:

```bash
backend/venv/bin/pip install mlx-whisper
```

(already included as an optional, platform-gated dependency in
`requirements.txt` — `pip install -r requirements.txt` installs it automatically
on macOS arm64, and skips it everywhere else). Word-level timestamps come
straight from Whisper's own decoder rather than a separate wav2vec2
forced-alignment pass, so they're slightly less precise than WhisperX's
alignment but self-contained and fast. `MLX_MODEL` selects the model repo
(default `mlx-community/whisper-medium-mlx`; smaller/larger variants exist
under the same [mlx-community](https://huggingface.co/mlx-community) org).

### Fast export (stream copy)

Cutting on arbitrary timestamps normally requires re-encoding, since a stream
copy can only start at a keyframe. With "Fast export" checked (or
`fast_export: true` on `/preview`/`/export`), any keep-range whose start lands
within `KEYFRAME_TOLERANCE` seconds of a real keyframe is extracted via stream
copy instead — no quality loss, much faster on longer videos. Everything else
still gets a frame-accurate re-encode. This only activates when the source is
H.264/AAC; if the final concat of mixed copy/re-encoded segments doesn't splice
cleanly, the export transparently falls back to a full re-encode rather than
producing a broken file.

## Folder structure at runtime

```
data/projects/<project-id>/
  source.<ext>       original upload, never modified or overwritten
  audio.wav           extracted mono 16kHz audio for transcription
  transcript.json     normalized transcript with word-level timestamps
  edits.json           current edit decisions (fillers, repeated words, false
                        starts, long pauses, and any manual cuts you added)
  preview.mp4          last generated preview

data/exports/
  <project-id>_<name>_cleaned.mp4
```

## Troubleshooting

- **"FFmpeg is not installed"** — run `brew install ffmpeg` and restart the backend.
- **WhisperX fails to load a model** — check you have enough free disk space (models
  are downloaded to `~/.cache` on first use) and that `backend/venv` was created with
  Python 3.12+ (`./scripts/setup.sh` handles this).
- **Transcription is very slow** — switch to a smaller `WHISPER_MODEL` (`small` or
  `base`) via an environment variable or `backend/.env`.
- **Export fails with "No content left to export"** — every detected filler was
  selected for removal and no video remains after cuts; deselect at least one edit.
- **A project's status is stuck** — refreshing the browser is safe; the backend job
  keeps running server-side and polling picks up wherever it left off. Check
  `GET /api/projects/{id}` for the current status and error field.
- **Unsupported media** — the upload endpoint probes the file with `ffprobe` and
  rejects files without a video stream; re-export the source in a standard container
  (MP4/MOV) if needed.
- **False-start edits show up unchecked** — that's intentional (`FALSE_START_DEFAULT_ENABLED=false`):
  phrase-restart detection is the most heuristic category, so it's surfaced for
  review but not removed until you opt in per-edit (or flip the default).
- **Fast export seems to silently take the slow path** — it only stream-copies
  H.264/AAC sources, and only cuts within `KEYFRAME_TOLERANCE` of a real keyframe;
  everything else re-encodes regardless of the checkbox. If the mixed-codec concat
  fails, it also falls back to a full re-encode automatically — correctness always
  wins over speed.

## Privacy

Video Cleaner performs **all** processing locally: audio extraction, transcription,
alignment, filler detection, and video export all run as local processes on your Mac
using FFmpeg and WhisperX. No video, audio, transcript, or project metadata is ever
uploaded to a cloud service, third-party API, or analytics endpoint. All data is
stored under `data/` in this repository's directory.

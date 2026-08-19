export interface Word {
  text: string;
  start: number | null;
  end: number | null;
  aligned: boolean;
}

export interface Segment {
  start: number;
  end: number;
  text: string;
  words: Word[];
}

export interface Transcript {
  language: string | null;
  duration: number | null;
  segments: Segment[];
}

export interface Edit {
  id: string;
  type: string;
  text: string;
  start: number;
  end: number;
  enabled: boolean;
}

export interface Project {
  id: string;
  original_filename: string;
  file_path: string | null;
  duration: number | null;
  status: string;
  language: string | null;
  whisper_model: string | null;
  created_at: string;
  updated_at: string;
  export_path: string | null;
  error: string | null;
}

// Whisper supports far more languages than this, but WhisperX's forced-alignment
// step needs a language-specific wav2vec2 model to produce word-level timestamps.
// This list is restricted to languages known to have one built into WhisperX
// (see whisperx/alignment.py's DEFAULT_ALIGN_MODELS_*) so every choice here gets
// full word-level editing, not just segment-level fallback.
export const SUPPORTED_LANGUAGES: { code: string; label: string }[] = [
  { code: "", label: "Auto-detect" },
  { code: "en", label: "English" },
  { code: "lv", label: "Latvian" },
];

export const ACTIVE_STATUSES = new Set([
  "extracting_audio",
  "transcribing",
  "aligning",
  "detecting_fillers",
  "exporting",
]);

export const EDIT_TYPE_LABELS: Record<string, string> = {
  filler: "filler word",
  repeated_word: "repeated word",
  false_start: "false start",
  long_pause: "long pause",
  manual: "manual",
};

export const STATUS_LABELS: Record<string, string> = {
  created: "Created",
  uploaded: "Uploaded",
  extracting_audio: "Extracting audio…",
  transcribing: "Transcribing…",
  aligning: "Aligning words…",
  detecting_fillers: "Detecting filler words…",
  ready: "Ready",
  exporting: "Exporting video…",
  completed: "Export complete",
  failed: "Failed",
};

// Coarse, stage-based progress. WhisperX/ffmpeg don't expose fine-grained
// percentages, so this reflects "which stage" rather than true sub-progress —
// the progress bar adds a pulse animation on top to signal it's still working
// within a stage rather than implying a precise number.
export const STATUS_PROGRESS: Record<string, number> = {
  created: 2,
  uploaded: 5,
  extracting_audio: 20,
  transcribing: 55,
  aligning: 75,
  detecting_fillers: 90,
  ready: 100,
  exporting: 40,
  completed: 100,
  failed: 100,
};

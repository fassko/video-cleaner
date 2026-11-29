import { Edit, Transcript, Word } from "./types";

const CONTAINMENT_EPS = 0.02;

/** Strip commas so "TE" and "TE," match as the same word. */
export function wordCore(text: string): string {
  return text.replace(/,/g, "");
}

/** Keep leading/trailing commas from the original while swapping the core text. */
export function applyWordCore(original: string, newCore: string): string {
  const core = wordCore(newCore);
  const lead = original.match(/^,*/)?.[0] ?? "";
  const withoutLead = original.slice(lead.length);
  const trail = withoutLead.match(/,*$/)?.[0] ?? "";
  return `${lead}${core}${trail}`;
}

function sameWord(a: Word, b: Word): boolean {
  if (a.start == null || a.end == null || b.start == null || b.end == null) return false;
  return Math.abs(a.start - b.start) < 0.01 && Math.abs(a.end - b.end) < 0.01;
}

function wordCoveredBy(edit: Edit, word: Word): boolean {
  if (word.start == null || word.end == null) return false;
  return edit.start <= word.start + CONTAINMENT_EPS && word.end <= edit.end + CONTAINMENT_EPS;
}

function wordsInEdit(transcript: Transcript, edit: Edit): Word[] {
  const words: Word[] = [];
  for (const segment of transcript.segments) {
    for (const word of segment.words) {
      if (wordCoveredBy(edit, word)) words.push(word);
    }
  }
  return words;
}

function rebuildSegmentText(words: Word[]): string {
  return words.map((w) => w.text).join(" ");
}

/** Rename one transcript word and rebuild its segment text for subtitles. */
export function renameTranscriptWord(transcript: Transcript, word: Word, text: string): Transcript {
  return {
    ...transcript,
    segments: transcript.segments.map((segment) => {
      let changed = false;
      const words = segment.words.map((candidate) => {
        if (!sameWord(candidate, word)) return candidate;
        changed = true;
        return { ...candidate, text: applyWordCore(candidate.text, text) };
      });
      if (!changed) return segment;
      return {
        ...segment,
        words,
        text: rebuildSegmentText(words),
      };
    }),
  };
}

/** Count words whose core text matches `text` (commas ignored). */
export function countMatchingWords(transcript: Transcript, text: string): number {
  const core = wordCore(text);
  let count = 0;
  for (const segment of transcript.segments) {
    for (const word of segment.words) {
      if (wordCore(word.text) === core) count += 1;
    }
  }
  return count;
}

/** Rename every transcript word whose core text matches `fromText` (commas ignored, kept in place). */
export function renameMatchingWords(transcript: Transcript, fromText: string, toText: string): Transcript {
  const fromCore = wordCore(fromText);
  return {
    ...transcript,
    segments: transcript.segments.map((segment) => {
      let changed = false;
      const words = segment.words.map((candidate) => {
        if (wordCore(candidate.text) !== fromCore) return candidate;
        changed = true;
        return { ...candidate, text: applyWordCore(candidate.text, toText) };
      });
      if (!changed) return segment;
      return {
        ...segment,
        words,
        text: rebuildSegmentText(words),
      };
    }),
  };
}

/** Refresh edit labels from the current transcript words they cover. */
export function syncEditLabels(edits: Edit[], transcript: Transcript): Edit[] {
  return edits.map((edit) => {
    if (edit.type === "long_pause") return edit;
    const words = wordsInEdit(transcript, edit);
    if (words.length === 0) return edit;
    const text = words.map((w) => w.text).join(" ");
    return text === edit.text ? edit : { ...edit, text };
  });
}

import { Edit, Transcript, Word } from "./types";

const CONTAINMENT_EPS = 0.02;

function wordCoveredBy(edit: Edit, word: Word): boolean {
  if (word.start == null || word.end == null) return false;
  return edit.start <= word.start + CONTAINMENT_EPS && word.end <= edit.end + CONTAINMENT_EPS;
}

function sameWord(a: Word, b: Word): boolean {
  if (a.start == null || a.end == null || b.start == null || b.end == null) return false;
  return Math.abs(a.start - b.start) < 0.01 && Math.abs(a.end - b.end) < 0.01;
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

function editFromWords(words: Word[], enabled: boolean, id: string): Edit {
  return {
    id,
    type: "manual",
    text: words.map((word) => word.text).join(" "),
    start: words[0].start as number,
    end: words[words.length - 1].end as number,
    enabled,
  };
}

/** Drop one word out of every manual cut that contains it. A cut that was only that word is removed; a longer cut shrinks or splits around the word. */
export function releaseManualWord(edits: Edit[], transcript: Transcript, word: Word): Edit[] {
  if (word.start == null || word.end == null) return edits;

  const next: Edit[] = [];
  for (const edit of edits) {
    if (edit.type !== "manual" || !wordCoveredBy(edit, word)) {
      next.push(edit);
      continue;
    }

    const groups: Word[][] = [];
    let current: Word[] = [];
    let removed = false;
    for (const covered of wordsInEdit(transcript, edit)) {
      if (sameWord(covered, word)) {
        removed = true;
        if (current.length > 0) {
          groups.push(current);
          current = [];
        }
        continue;
      }
      current.push(covered);
    }
    if (current.length > 0) groups.push(current);

    if (!removed) {
      const exact =
        Math.abs(edit.start - word.start) < 0.01 && Math.abs(edit.end - word.end) < 0.01;
      if (!exact) next.push(edit);
      continue;
    }

    groups.forEach((group, index) => {
      const id = index === 0 ? edit.id : `manual_${Math.random().toString(36).slice(2, 10)}`;
      next.push(editFromWords(group, edit.enabled, id));
    });
  }

  next.sort((a, b) => a.start - b.start);
  return next;
}

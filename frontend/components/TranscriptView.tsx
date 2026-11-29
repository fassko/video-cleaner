"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { countMatchingWords, wordCore } from "@/lib/transcriptEdits";
import { Edit, Transcript, Word } from "@/lib/types";

interface ManualRange {
  start: number;
  end: number;
  text: string;
}

interface Props {
  transcript: Transcript;
  edits: Edit[];
  onToggleEdit: (edit: Edit) => void;
  onManualSelect: (range: ManualRange) => void;
  onReleaseManualWord: (word: Word) => void;
  onRenameWord: (word: Word, text: string, options?: { all?: boolean }) => void;
}

interface FlatWord {
  word: Word;
  segmentBreakBefore: boolean;
}

const CONTAINMENT_EPS = 0.02;
const DOUBLE_CLICK_MS = 250;

/** The most specific (shortest) edit covering a word — so a filler inside a retake toggles the filler. */
function findWordEdit(edits: Edit[], word: Word): Edit | undefined {
  if (word.start == null || word.end == null) return undefined;
  let best: Edit | undefined;
  for (const e of edits) {
    if (
      e.type !== "long_pause" &&
      e.start <= (word.start as number) + CONTAINMENT_EPS &&
      (word.end as number) <= e.end + CONTAINMENT_EPS &&
      (!best || e.end - e.start < best.end - best.start)
    ) {
      best = e;
    }
  }
  return best;
}

/** Retake edits that begin at this word, with their take number within the group. */
function retakeStartingAt(
  edits: Edit[],
  word: Word
): { edit: Edit; take: number; total: number } | undefined {
  if (word.start == null) return undefined;
  const edit = edits.find(
    (e) => e.type === "retake" && e.group_id && Math.abs(e.start - (word.start as number)) < 0.01
  );
  if (!edit) return undefined;
  const takes = edits
    .filter((e) => e.type === "retake" && e.group_id === edit.group_id)
    .sort((a, b) => a.start - b.start);
  return { edit, take: takes.indexOf(edit) + 1, total: takes.length };
}

/**
 * Pause edits shown before `next`. Measured-silence pauses may overlap the
 * neighbouring words' timestamps (Whisper stretches words over silence), and a
 * gap split by a breath holds two pauses — so a pause belongs to the gap whose
 * word midpoints bracket its own midpoint.
 */
function findPausesBetween(edits: Edit[], prev: Word | undefined, next: Word): Edit[] {
  if (next.start == null || next.end == null) return [];
  const nextMid = (next.start + next.end) / 2;
  const prevMid =
    prev?.start != null && prev?.end != null ? (prev.start + prev.end) / 2 : -Infinity;
  return edits.filter((e) => {
    if (e.type !== "long_pause") return false;
    const mid = (e.start + e.end) / 2;
    return mid >= prevMid && mid < nextMid;
  });
}

function flattenWords(transcript: Transcript): FlatWord[] {
  const flat: FlatWord[] = [];
  transcript.segments.forEach((seg, si) => {
    seg.words.forEach((word, wi) => {
      flat.push({ word, segmentBreakBefore: wi === 0 && si > 0 });
    });
  });
  return flat;
}

export default function TranscriptView({
  transcript,
  edits,
  onToggleEdit,
  onManualSelect,
  onReleaseManualWord,
  onRenameWord,
}: Props) {
  const flat = flattenWords(transcript);
  const [dragStart, setDragStart] = useState<number | null>(null);
  const [dragEnd, setDragEnd] = useState<number | null>(null);
  const [editingIdx, setEditingIdx] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const pendingClickRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const skipBlurCommitRef = useRef(false);

  const clearPendingClick = useCallback(() => {
    if (pendingClickRef.current) {
      clearTimeout(pendingClickRef.current);
      pendingClickRef.current = null;
    }
  }, []);

  const finalizeSelection = useCallback(
    (startIdx: number, endIdx: number) => {
      const lo = Math.min(startIdx, endIdx);
      const hi = Math.max(startIdx, endIdx);

      if (lo === hi) {
        const word = flat[lo].word;
        const existing = findWordEdit(edits, word);
        if (existing?.type === "manual") {
          onReleaseManualWord(word);
          return;
        }
        if (existing) {
          onToggleEdit(existing);
          return;
        }
      }

      const covered = flat.slice(lo, hi + 1).filter((f) => f.word.start != null && f.word.end != null);
      if (covered.length === 0) return;

      const start = covered[0].word.start as number;
      const end = covered[covered.length - 1].word.end as number;
      const text = covered.map((f) => f.word.text).join(" ");
      onManualSelect({ start, end, text });
    },
    [edits, flat, onToggleEdit, onManualSelect, onReleaseManualWord]
  );

  useEffect(() => {
    if (dragStart === null || editingIdx !== null) return;

    function finish() {
      const start = dragStart as number;
      const end = dragEnd ?? (dragStart as number);
      setDragStart(null);
      setDragEnd(null);

      if (start === end) {
        clearPendingClick();
        pendingClickRef.current = setTimeout(() => {
          finalizeSelection(start, end);
          pendingClickRef.current = null;
        }, DOUBLE_CLICK_MS);
        return;
      }

      finalizeSelection(start, end);
    }

    window.addEventListener("mouseup", finish);
    return () => window.removeEventListener("mouseup", finish);
  }, [dragStart, dragEnd, finalizeSelection, editingIdx, clearPendingClick]);

  useEffect(() => () => clearPendingClick(), [clearPendingClick]);

  useEffect(() => {
    if (editingIdx === null) return;
    inputRef.current?.focus();
    inputRef.current?.select();
  }, [editingIdx]);

  function commitRename(idx: number, all = false) {
    const word = flat[idx]?.word;
    const next = wordCore(draft.trim());
    setEditingIdx(null);
    setDraft("");
    if (!word || !next || next === wordCore(word.text)) return;
    onRenameWord(word, next, { all });
  }

  function cancelRename() {
    setEditingIdx(null);
    setDraft("");
  }

  function beginRename(idx: number) {
    clearPendingClick();
    setDragStart(null);
    setDragEnd(null);
    setEditingIdx(idx);
    setDraft(wordCore(flat[idx].word.text));
  }

  function holdBlurCommit() {
    skipBlurCommitRef.current = true;
  }

  const isDragging = dragStart !== null && dragEnd !== null;
  const dragLo = isDragging ? Math.min(dragStart as number, dragEnd as number) : null;
  const dragHi = isDragging ? Math.max(dragStart as number, dragEnd as number) : null;

  return (
    <div className="select-none rounded-lg border border-zinc-200 bg-white p-4 leading-8 text-[15px] text-zinc-800">
      <p className="mb-2 text-xs text-zinc-400">
        Click a highlighted word to toggle it. Click a purple word to undo that cut. Double-click any
        word to rename it — Enter saves this word, ✓ all updates every match in the transcript. Drag
        across words to mark a manual cut.
      </p>
      {flat.map((item, idx) => {
        const { word } = item;
        const wordEdit = findWordEdit(edits, word);
        const prev = flat[idx - 1]?.word;
        const pauseEdits = findPausesBetween(edits, prev, word);
        const retake = retakeStartingAt(edits, word);
        const inDragRange = dragLo !== null && dragHi !== null && idx >= dragLo && idx <= dragHi;

        let wordClass = "cursor-pointer rounded px-1 mx-0.5 transition-colors";
        if (wordEdit?.type === "manual") {
          wordClass += wordEdit.enabled
            ? " bg-purple-100 text-purple-700 line-through decoration-purple-400"
            : " bg-purple-50 text-purple-500";
        } else if (wordEdit?.type === "retake") {
          wordClass += wordEdit.enabled
            ? " bg-red-100 text-red-700 line-through decoration-red-400"
            : " bg-rose-50 text-rose-900";
        } else if (wordEdit) {
          wordClass += wordEdit.enabled
            ? " bg-red-100 text-red-700 line-through decoration-red-400"
            : " bg-amber-100 text-amber-800";
        }
        if (inDragRange) wordClass += " ring-2 ring-blue-400 bg-blue-50";

        const matchCount =
          editingIdx === idx ? countMatchingWords(transcript, wordCore(flat[idx].word.text)) : 0;

        const wordNode =
          editingIdx === idx ? (
            <span className="mx-0.5 inline-flex items-center gap-1 rounded border border-blue-400 bg-white px-1 py-0 align-baseline">
              <input
                ref={inputRef}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onBlur={() => {
                  if (skipBlurCommitRef.current) return;
                  commitRename(idx);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    commitRename(idx);
                  } else if (e.key === "Escape") {
                    e.preventDefault();
                    cancelRename();
                  }
                }}
                onMouseDown={(e) => e.stopPropagation()}
                className="min-w-[3ch] border-0 bg-transparent px-0 py-0 text-[15px] leading-8 text-zinc-800 outline-none"
                style={{ width: `${Math.max(3, draft.length + 1)}ch` }}
              />
              <button
                type="button"
                title={
                  matchCount > 1
                    ? `Rename all ${matchCount} matching words in the transcript`
                    : "Rename this word everywhere in the transcript"
                }
                onMouseDown={(e) => {
                  e.preventDefault();
                  holdBlurCommit();
                }}
                onClick={() => commitRename(idx, true)}
                className="inline-flex h-5 items-center gap-0.5 rounded bg-blue-600 px-1.5 text-[11px] font-semibold text-white hover:bg-blue-700"
              >
                ✓ all{matchCount > 1 ? ` (${matchCount})` : ""}
              </button>
            </span>
          ) : (
            <span
              onMouseDown={() => {
                if (editingIdx !== null) return;
                setDragStart(idx);
                setDragEnd(idx);
              }}
              onMouseEnter={() => {
                if (dragStart !== null) setDragEnd(idx);
              }}
              onDoubleClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                beginRename(idx);
              }}
              title={
                wordEdit?.type === "manual"
                  ? "Marked as a manual cut — click to undo, double-click to rename"
                  : wordEdit
                    ? wordEdit.enabled
                      ? "Marked for removal — click to keep, double-click to rename"
                      : "Kept — click to remove, double-click to rename"
                    : "Double-click to rename · drag across words to mark a manual cut"
              }
              className={wordClass}
            >
              {word.text}
            </span>
          );

        return (
          <span key={idx}>
            {item.segmentBreakBefore && <br />}
            {pauseEdits.map((pauseEdit) => (
              <span
                key={pauseEdit.id}
                onClick={() => onToggleEdit(pauseEdit)}
                title={
                  pauseEdit.enabled
                    ? "Long pause marked for trimming — click to keep"
                    : "Pause kept — click to trim"
                }
                className={`mx-0.5 inline-flex cursor-pointer select-none items-center rounded-full px-2 py-0.5 text-xs font-medium ${
                  pauseEdit.enabled ? "bg-sky-100 text-sky-700" : "bg-zinc-100 text-zinc-400"
                }`}
              >
                ⏸ {(pauseEdit.end - pauseEdit.start).toFixed(1)}s
              </span>
            ))}{" "}
            {retake && (
              <span
                title={
                  retake.take === retake.total
                    ? "Last take of a retake group — the suggested one to keep"
                    : "Earlier take of a retake group — see Retakes below"
                }
                className={`mx-0.5 inline-flex select-none items-center rounded-full px-2 py-0.5 text-xs font-medium ${
                  retake.edit.enabled ? "bg-zinc-100 text-zinc-400" : "bg-rose-100 text-rose-700"
                }`}
              >
                take {retake.take}/{retake.total}
              </span>
            )}
            {wordNode}
          </span>
        );
      })}
    </div>
  );
}

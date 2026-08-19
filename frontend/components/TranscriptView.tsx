"use client";

import { useCallback, useEffect, useState } from "react";
import { Edit, Transcript, Word } from "@/lib/types";

interface ManualRange {
  start: number;
  end: number;
  text: string;
}

interface Props {
  transcript: Transcript;
  edits: Edit[];
  onToggleWord: (word: Word) => void;
  onTogglePause: (edit: Edit) => void;
  onManualSelect: (range: ManualRange) => void;
}

interface FlatWord {
  word: Word;
  segmentBreakBefore: boolean;
}

const CONTAINMENT_EPS = 0.02;

function findWordEdit(edits: Edit[], word: Word): Edit | undefined {
  if (word.start == null || word.end == null) return undefined;
  return edits.find(
    (e) =>
      e.type !== "long_pause" &&
      e.start <= (word.start as number) + CONTAINMENT_EPS &&
      (word.end as number) <= e.end + CONTAINMENT_EPS
  );
}

function findPauseBetween(edits: Edit[], prevEnd: number | null, nextStart: number | null): Edit | undefined {
  if (prevEnd == null || nextStart == null) return undefined;
  return edits.find(
    (e) => e.type === "long_pause" && e.start >= prevEnd - 0.05 && e.end <= nextStart + 0.05
  );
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
  onToggleWord,
  onTogglePause,
  onManualSelect,
}: Props) {
  const flat = flattenWords(transcript);
  const [dragStart, setDragStart] = useState<number | null>(null);
  const [dragEnd, setDragEnd] = useState<number | null>(null);

  const finalizeSelection = useCallback(
    (startIdx: number, endIdx: number) => {
      const lo = Math.min(startIdx, endIdx);
      const hi = Math.max(startIdx, endIdx);

      if (lo === hi) {
        const existing = findWordEdit(edits, flat[lo].word);
        if (existing && existing.type !== "manual") {
          onToggleWord(flat[lo].word);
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
    [edits, flat, onToggleWord, onManualSelect]
  );

  useEffect(() => {
    if (dragStart === null) return;

    function finish() {
      finalizeSelection(dragStart as number, dragEnd ?? (dragStart as number));
      setDragStart(null);
      setDragEnd(null);
    }

    window.addEventListener("mouseup", finish);
    return () => window.removeEventListener("mouseup", finish);
  }, [dragStart, dragEnd, finalizeSelection]);

  const isDragging = dragStart !== null && dragEnd !== null;
  const dragLo = isDragging ? Math.min(dragStart as number, dragEnd as number) : null;
  const dragHi = isDragging ? Math.max(dragStart as number, dragEnd as number) : null;

  return (
    <div className="select-none rounded-lg border border-zinc-200 bg-white p-4 leading-8 text-[15px] text-zinc-800">
      <p className="mb-2 text-xs text-zinc-400">
        Click a highlighted word to toggle it. Click-and-drag across any words to mark a manual cut.
      </p>
      {flat.map((item, idx) => {
        const { word } = item;
        const wordEdit = findWordEdit(edits, word);
        const prev = flat[idx - 1]?.word;
        const pauseEdit = findPauseBetween(edits, prev?.end ?? null, word.start ?? null);
        const inDragRange = dragLo !== null && dragHi !== null && idx >= dragLo && idx <= dragHi;

        let wordClass = "cursor-pointer rounded px-1 mx-0.5 transition-colors";
        if (wordEdit?.type === "manual") {
          wordClass += wordEdit.enabled
            ? " bg-purple-100 text-purple-700 line-through decoration-purple-400"
            : " bg-purple-50 text-purple-500";
        } else if (wordEdit) {
          wordClass += wordEdit.enabled
            ? " bg-red-100 text-red-700 line-through decoration-red-400"
            : " bg-amber-100 text-amber-800";
        }
        if (inDragRange) wordClass += " ring-2 ring-blue-400 bg-blue-50";

        const wordNode = (
          <span
            onMouseDown={() => {
              setDragStart(idx);
              setDragEnd(idx);
            }}
            onMouseEnter={() => {
              if (dragStart !== null) setDragEnd(idx);
            }}
            title={
              wordEdit
                ? wordEdit.enabled
                  ? "Marked for removal — click to keep"
                  : "Kept — click to remove"
                : "Drag across words to mark a manual cut"
            }
            className={wordClass}
          >
            {word.text}
          </span>
        );

        return (
          <span key={idx}>
            {item.segmentBreakBefore && <br />}
            {pauseEdit && (
              <span
                onClick={() => onTogglePause(pauseEdit)}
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
            )}{" "}
            {wordNode}
          </span>
        );
      })}
    </div>
  );
}

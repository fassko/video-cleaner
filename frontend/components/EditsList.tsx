"use client";

import { formatTimestamp } from "@/lib/format";
import { EDIT_TYPE_LABELS, Edit } from "@/lib/types";

interface Props {
  edits: Edit[];
  onToggle: (id: string) => void;
  onRemove: (id: string) => void;
  onSelectAll: () => void;
  onDeselectAll: () => void;
}

const TYPE_BADGE_STYLES: Record<string, string> = {
  filler: "bg-amber-100 text-amber-700",
  repeated_word: "bg-purple-100 text-purple-700",
  false_start: "bg-orange-100 text-orange-700",
  retake: "bg-rose-100 text-rose-700",
  long_pause: "bg-sky-100 text-sky-700",
  manual: "bg-zinc-200 text-zinc-700",
};

export default function EditsList({ edits, onToggle, onRemove, onSelectAll, onDeselectAll }: Props) {
  const enabledCount = edits.filter((e) => e.enabled).length;
  const removedSeconds = edits
    .filter((e) => e.enabled)
    .reduce((sum, e) => sum + (e.end - e.start), 0);

  const byType = new Map<string, number>();
  for (const e of edits) byType.set(e.type, (byType.get(e.type) ?? 0) + 1);

  return (
    <div className="rounded-lg border border-zinc-200 bg-white p-4">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="font-medium text-zinc-800">Detected edits</h3>
        <div className="flex gap-2 text-sm">
          <button onClick={onSelectAll} className="text-blue-600 hover:underline">
            Select all
          </button>
          <span className="text-zinc-300">|</span>
          <button onClick={onDeselectAll} className="text-blue-600 hover:underline">
            Deselect all
          </button>
        </div>
      </div>

      <ul className="max-h-64 divide-y divide-zinc-100 overflow-y-auto">
        {edits.map((edit) => (
          <li
            key={edit.id}
            onClick={() => onToggle(edit.id)}
            className="flex cursor-pointer items-center gap-3 py-1.5 text-sm hover:bg-zinc-50"
          >
            <span
              className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[10px] ${
                edit.enabled ? "border-red-500 bg-red-500 text-white" : "border-zinc-300 text-transparent"
              }`}
            >
              ✓
            </span>
            <span className="font-mono text-zinc-500">{formatTimestamp(edit.start)}</span>
            <span
              className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                TYPE_BADGE_STYLES[edit.type] ?? "bg-zinc-100 text-zinc-600"
              }`}
            >
              {EDIT_TYPE_LABELS[edit.type] ?? edit.type}
            </span>
            <span className="truncate text-zinc-800">
              {edit.type === "long_pause" ? `${(edit.end - edit.start).toFixed(1)}s of silence` : edit.text}
            </span>
            {edit.type === "manual" && (
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  onRemove(edit.id);
                }}
                title="Remove this manual cut"
                className="ml-auto shrink-0 text-zinc-400 hover:text-red-600"
              >
                ✕
              </button>
            )}
          </li>
        ))}
        {edits.length === 0 && (
          <li className="py-4 text-center text-sm text-zinc-400">No edits detected.</li>
        )}
      </ul>

      <div className="mt-3 border-t border-zinc-100 pt-3 text-sm text-zinc-600">
        <div>
          {enabledCount} of {edits.length} edits selected — {removedSeconds.toFixed(1)}s selected for removal
        </div>
        {byType.size > 0 && (
          <div className="mt-1 text-xs text-zinc-400">
            {Array.from(byType.entries())
              .map(([type, count]) => `${count} ${EDIT_TYPE_LABELS[type] ?? type}${count === 1 ? "" : "s"}`)
              .join(" · ")}
          </div>
        )}
      </div>
    </div>
  );
}

"use client";

import { formatTimestamp } from "@/lib/format";
import { Edit } from "@/lib/types";

interface Props {
  edits: Edit[];
  onChooseTake: (groupId: string, keepId: string | null) => void;
  onKeepLastTakes: () => void;
}

export default function RetakeGroups({ edits, onChooseTake, onKeepLastTakes }: Props) {
  const groups = new Map<string, Edit[]>();
  for (const e of edits) {
    if (e.type !== "retake" || !e.group_id) continue;
    const list = groups.get(e.group_id) ?? [];
    list.push(e);
    groups.set(e.group_id, list);
  }
  if (groups.size === 0) return null;

  const sorted = Array.from(groups.entries())
    .map(([id, takes]) => [id, [...takes].sort((a, b) => a.start - b.start)] as const)
    .sort((a, b) => a[1][0].start - b[1][0].start);

  return (
    <div className="rounded-lg border border-zinc-200 bg-white p-4">
      <div className="mb-1 flex items-center justify-between">
        <h3 className="font-medium text-zinc-800">
          Retakes <span className="text-sm font-normal text-zinc-400">({sorted.length})</span>
        </h3>
        <button onClick={onKeepLastTakes} className="text-sm text-blue-600 hover:underline">
          Keep last take everywhere
        </button>
      </div>
      <p className="mb-3 text-xs text-zinc-400">
        Lines you said more than once. Pick the take to keep — the others are cut. Nothing is cut
        until you choose.
      </p>

      <ol className="grid gap-3">
        {sorted.map(([groupId, takes]) => {
          const cutCount = takes.filter((t) => t.enabled).length;
          const keepAll = cutCount === 0;
          const kept = cutCount === takes.length - 1 ? takes.find((t) => !t.enabled) : undefined;
          return (
            <li key={groupId} className="rounded-md border border-zinc-100 p-2">
              <ul className="grid gap-1">
                {takes.map((take, i) => {
                  const isKept = kept?.id === take.id;
                  const isLast = i === takes.length - 1;
                  return (
                    <li key={take.id}>
                      <button
                        onClick={() => onChooseTake(groupId, take.id)}
                        className={`flex w-full items-start gap-2 rounded px-2 py-1 text-left text-sm ${
                          isKept ? "bg-emerald-50 ring-1 ring-emerald-300" : "hover:bg-zinc-50"
                        }`}
                      >
                        <span
                          className={`mt-1 h-3 w-3 shrink-0 rounded-full border ${
                            isKept ? "border-emerald-500 bg-emerald-500" : "border-zinc-300"
                          }`}
                        />
                        <span className="shrink-0 font-mono text-zinc-500">{formatTimestamp(take.start)}</span>
                        <span
                          className={
                            take.enabled ? "text-zinc-400 line-through decoration-red-300" : "text-zinc-800"
                          }
                        >
                          {take.text}
                        </span>
                        {isLast && !kept && (
                          <span className="ml-auto shrink-0 rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-medium text-rose-700">
                            suggested
                          </span>
                        )}
                      </button>
                    </li>
                  );
                })}
              </ul>
              {!keepAll && (
                <button
                  onClick={() => onChooseTake(groupId, null)}
                  className="mt-1 px-2 text-xs text-zinc-500 hover:underline"
                >
                  Not a retake — keep all
                </button>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

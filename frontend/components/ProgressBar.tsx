"use client";

import { ACTIVE_STATUSES, STATUS_LABELS, STATUS_PROGRESS } from "@/lib/types";

interface Props {
  status: string;
}

export default function ProgressBar({ status }: Props) {
  const pct = STATUS_PROGRESS[status] ?? 0;
  const isFailed = status === "failed";
  const isDone = status === "ready" || status === "completed";
  const isActive = ACTIVE_STATUSES.has(status);

  const barColor = isFailed ? "bg-red-500" : isDone ? "bg-green-500" : "bg-blue-500";

  return (
    <div>
      <div className="flex items-center justify-between text-xs text-zinc-500">
        <span>{STATUS_LABELS[status] ?? status}</span>
        <span className="font-mono">{isFailed ? "—" : `${pct}%`}</span>
      </div>
      <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-zinc-100">
        <div
          className={`h-full rounded-full transition-[width] duration-700 ease-out ${barColor} ${
            isActive ? "animate-pulse" : ""
          }`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

"use client";

import { useCallback, useEffect, useState } from "react";
import { deleteProject, listProjects, mediaUrl } from "@/lib/api";
import { ACTIVE_STATUSES, Project, STATUS_LABELS } from "@/lib/types";

interface Props {
  refreshSignal: number;
  currentProjectId: string | null;
  onOpen: (project: Project) => void;
  onDeleted: (projectId: string) => void;
}

const STATUS_BADGE: Record<string, string> = {
  completed: "bg-green-100 text-green-700",
  ready: "bg-blue-100 text-blue-700",
  failed: "bg-red-100 text-red-700",
};

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
  } catch {
    return iso;
  }
}

export default function ProjectHistory({ refreshSignal, currentProjectId, onOpen, onDeleted }: Props) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [rowError, setRowError] = useState<{ id: string; message: string } | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const list = await listProjects();
      setProjects(list);
    } catch {
      // Silently ignore — history is a convenience panel, not critical path.
    } finally {
      setLoading(false);
    }
  }, []);

  async function handleDelete(p: Project) {
    if (ACTIVE_STATUSES.has(p.status)) {
      setRowError({ id: p.id, message: "A job is still running on this project — try again shortly." });
      return;
    }
    if (!window.confirm(`Delete "${p.original_filename}"? This removes its video, transcript, and export permanently.`)) {
      return;
    }
    setRowError(null);
    setDeletingId(p.id);
    try {
      await deleteProject(p.id);
      setProjects((prev) => prev.filter((item) => item.id !== p.id));
      onDeleted(p.id);
    } catch (err) {
      setRowError({ id: p.id, message: err instanceof Error ? err.message : String(err) });
    } finally {
      setDeletingId(null);
    }
  }

  useEffect(() => {
    // Fetch the project list from the backend on mount / refresh signal.
    refresh(); // eslint-disable-line react-hooks/set-state-in-effect
  }, [refresh, refreshSignal]);

  if (projects.length === 0 && !loading) return null;

  const visible = expanded ? projects : projects.slice(0, 5);

  return (
    <div className="mt-6 rounded-lg border border-zinc-200 bg-white p-4">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="font-medium text-zinc-800">Previous projects</h3>
        <button onClick={refresh} className="text-xs text-blue-600 hover:underline">
          Refresh
        </button>
      </div>

      <ul className="divide-y divide-zinc-100">
        {visible.map((p) => (
          <li key={p.id}>
            <div
              className={`flex flex-wrap items-center gap-3 py-2 text-sm ${
                p.id === currentProjectId ? "bg-zinc-50" : ""
              }`}
            >
              <span className="min-w-0 flex-1 truncate text-zinc-800">{p.original_filename}</span>
              <span className="whitespace-nowrap text-xs text-zinc-400">{formatDate(p.created_at)}</span>
              <span
                className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ${
                  STATUS_BADGE[p.status] ?? "bg-zinc-100 text-zinc-600"
                }`}
              >
                {STATUS_LABELS[p.status] ?? p.status}
              </span>
              {(p.status === "ready" || p.status === "completed") && (
                <button onClick={() => onOpen(p)} className="text-xs text-blue-600 hover:underline">
                  Open
                </button>
              )}
              {p.status === "completed" && p.export_path && (
                <a
                  href={mediaUrl(p.export_path, "exports")}
                  download
                  className="text-xs text-blue-600 hover:underline"
                >
                  Download
                </a>
              )}
              <button
                onClick={() => handleDelete(p)}
                disabled={deletingId === p.id}
                className="text-xs text-red-500 hover:underline disabled:opacity-50"
              >
                {deletingId === p.id ? "Deleting…" : "Delete"}
              </button>
            </div>
            {rowError?.id === p.id && (
              <div className="pb-2 text-xs text-red-600">{rowError.message}</div>
            )}
          </li>
        ))}
      </ul>

      {projects.length > 5 && (
        <button
          onClick={() => setExpanded((v) => !v)}
          className="mt-2 text-xs text-zinc-400 hover:text-zinc-600"
        >
          {expanded ? "Show fewer" : `Show all ${projects.length}`}
        </button>
      )}
    </div>
  );
}

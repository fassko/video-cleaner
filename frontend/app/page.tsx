"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Uploader from "@/components/Uploader";
import TranscriptView from "@/components/TranscriptView";
import EditsList from "@/components/EditsList";
import RetakeGroups from "@/components/RetakeGroups";
import TimingStatus from "@/components/TimingStatus";
import ProgressBar from "@/components/ProgressBar";
import ProjectHistory from "@/components/ProjectHistory";
import {
  createProject,
  getCapabilities,
  getProject,
  realignTranscript,
  getTranscript,
  mediaUrl,
  requestExport,
  requestPreview,
  redetectPauses,
  startTranscription,
  subtitlesUrl,
  updateEdits,
  updateTranscript,
  uploadVideo,
} from "@/lib/api";
import { releaseManualWord } from "@/lib/manualEdits";
import { renameMatchingWords, renameTranscriptWord, syncEditLabels } from "@/lib/transcriptEdits";
import {
  ACTIVE_STATUSES,
  AlignerChoice,
  Capabilities,
  Edit,
  PAUSE_PRESETS,
  PausePreset,
  Project,
  SUPPORTED_LANGUAGES,
  Transcript,
  Word,
} from "@/lib/types";

export default function Home() {
  const [project, setProject] = useState<Project | null>(null);
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [edits, setEdits] = useState<Edit[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [fastExport, setFastExport] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [historyRefresh, setHistoryRefresh] = useState(0);
  const [language, setLanguage] = useState("");
  const [pausePreset, setPausePreset] = useState<PausePreset>("standard");
  const [aligner, setAligner] = useState<AlignerChoice>("auto");
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const exportPanelRef = useRef<HTMLDivElement | null>(null);

  const stopPolling = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const pollProject = useCallback((projectId: string) => {
    stopPolling();
    // The interval always stops itself as soon as a terminal status is seen,
    // so a ready/completed/failed status is only ever handled once per poll.
    pollRef.current = setInterval(async () => {
      try {
        const p = await getProject(projectId);
        setProject(p);
        if (p.status === "ready") {
          stopPolling();
          setBusy(false);
          const { transcript: t, edits: e } = await getTranscript(projectId);
          setTranscript(t);
          setEdits(e);
          // A failed re-align returns to "ready" (the old transcript is still valid) with an error.
          if (p.error) setError(p.error);
        } else if (p.status === "completed") {
          stopPolling();
          setBusy(false);
        } else if (p.status === "failed") {
          stopPolling();
          setBusy(false);
          setError(p.error ?? "Something went wrong.");
        }
      } catch (err) {
        stopPolling();
        setBusy(false);
        setError(err instanceof Error ? err.message : String(err));
      }
    }, 1500);
  }, [stopPolling]);

  useEffect(() => stopPolling, [stopPolling]);

  useEffect(() => {
    getCapabilities()
      .then(setCapabilities)
      .catch(() => setCapabilities(null));
  }, []);

  async function handleFile(file: File) {
    setError(null);
    setBusy(true);
    setTranscript(null);
    setEdits([]);
    setPreviewUrl(null);
    try {
      const created = await createProject(file.name);
      const uploaded = await uploadVideo(created.id, file);
      setProject(uploaded);
      await startTranscription(uploaded.id, { language: language || undefined, pausePreset, aligner });
      setProject((prev) => (prev ? { ...prev, status: "extracting_audio" } : prev));
      pollProject(uploaded.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleRealign() {
    if (!project) return;
    if (
      !window.confirm(
        "Re-time every word with MFA? Detected edits will be re-detected for the new timing " +
          "(your manual cuts and renamed words are kept)."
      )
    )
      return;
    setError(null);
    setPreviewUrl(null);
    try {
      await realignTranscript(project.id, pausePreset);
      setProject((prev) => (prev ? { ...prev, status: "aligning" } : prev));
      pollProject(project.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function changePausePreset(next: PausePreset) {
    setPausePreset(next);
    if (!project || !transcript) return;
    try {
      const { edits: e } = await redetectPauses(project.id, next);
      setEdits(e);
      setPreviewUrl(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  function toggleEdit(id: string) {
    setEdits((prev) => {
      const next = prev.map((e) => (e.id === id ? { ...e, enabled: !e.enabled } : e));
      if (project) updateEdits(project.id, next).catch((err) => setError(String(err)));
      return next;
    });
  }

  /** Keep one take of a retake group and cut the others; `keepId === null` keeps every take. */
  function chooseTake(groupId: string, keepId: string | null) {
    setEdits((prev) => {
      const next = prev.map((e) =>
        e.type === "retake" && e.group_id === groupId
          ? { ...e, enabled: keepId !== null && e.id !== keepId }
          : e
      );
      if (project) updateEdits(project.id, next).catch((err) => setError(String(err)));
      return next;
    });
  }

  function keepLastTakes() {
    setEdits((prev) => {
      const last = new Map<string, Edit>();
      for (const e of prev) {
        if (e.type !== "retake" || !e.group_id) continue;
        const cur = last.get(e.group_id);
        if (!cur || e.start > cur.start) last.set(e.group_id, e);
      }
      const next = prev.map((e) =>
        e.type === "retake" && e.group_id
          ? { ...e, enabled: last.get(e.group_id)?.id !== e.id }
          : e
      );
      if (project) updateEdits(project.id, next).catch((err) => setError(String(err)));
      return next;
    });
  }

  function removeEdit(id: string) {
    setEdits((prev) => {
      const next = prev.filter((e) => e.id !== id);
      if (project) updateEdits(project.id, next).catch((err) => setError(String(err)));
      return next;
    });
  }

  function addManualEdit(range: { start: number; end: number; text: string }) {
    const newEdit: Edit = {
      id: `manual_${Math.random().toString(36).slice(2, 10)}`,
      type: "manual",
      text: range.text,
      start: range.start,
      end: range.end,
      enabled: true,
    };
    setEdits((prev) => {
      const next = [...prev, newEdit].sort((a, b) => a.start - b.start);
      if (project) updateEdits(project.id, next).catch((err) => setError(String(err)));
      return next;
    });
  }

  function undoManualWord(word: Word) {
    if (!transcript || word.start == null || word.end == null) return;
    setEdits((prev) => {
      const next = releaseManualWord(prev, transcript, word);
      if (project) updateEdits(project.id, next).catch((err) => setError(String(err)));
      return next;
    });
  }

  function renameWord(word: Word, text: string, options?: { all?: boolean }) {
    if (!transcript || word.start == null || word.end == null) return;
    const nextTranscript = options?.all
      ? renameMatchingWords(transcript, word.text, text)
      : renameTranscriptWord(transcript, word, text);
    const nextEdits = syncEditLabels(edits, nextTranscript);
    const editsChanged = nextEdits.some((edit, i) => edit.text !== edits[i]?.text);
    setTranscript(nextTranscript);
    setEdits(nextEdits);
    if (!project) return;
    updateTranscript(project.id, nextTranscript).catch((err) => setError(String(err)));
    if (editsChanged) {
      updateEdits(project.id, nextEdits).catch((err) => setError(String(err)));
    }
  }

  function setAll(enabled: boolean) {
    setEdits((prev) => {
      const next = prev.map((e) => ({ ...e, enabled }));
      if (project) updateEdits(project.id, next).catch((err) => setError(String(err)));
      return next;
    });
  }

  async function handlePreview() {
    if (!project) return;
    setError(null);
    setBusy(true);
    setPreviewLoading(true);
    setPreviewUrl(null);
    try {
      const result = await requestPreview(project.id, { fast_export: fastExport });
      setPreviewUrl(mediaUrl(result.preview_path, "projects"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
      setPreviewLoading(false);
    }
  }

  async function handleExport() {
    if (!project) return;
    setError(null);
    setBusy(true);
    setProject((prev) => (prev ? { ...prev, status: "exporting" } : prev));
    try {
      await requestExport(project.id, { fast_export: fastExport });
      pollProject(project.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  }

  useEffect(() => {
    if (project?.status === "completed") {
      exportPanelRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
    if (project?.status === "ready" || project?.status === "completed" || project?.status === "failed") {
      // Sync the history panel with the backend whenever a job reaches a terminal state.
      setHistoryRefresh((n) => n + 1); // eslint-disable-line react-hooks/set-state-in-effect
    }
  }, [project?.status]);

  function handleProjectDeleted(deletedId: string) {
    if (project?.id === deletedId) {
      stopPolling();
      setProject(null);
      setTranscript(null);
      setEdits([]);
      setPreviewUrl(null);
      setBusy(false);
    }
  }

  async function openProject(p: Project) {
    stopPolling();
    setError(null);
    setBusy(false);
    setPreviewUrl(null);
    setProject(p);
    setTranscript(null);
    setEdits([]);
    if (p.status === "ready" || p.status === "completed") {
      try {
        const { transcript: t, edits: e } = await getTranscript(p.id);
        setTranscript(t);
        setEdits(e);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      }
    }
  }

  const isProcessing = project ? ACTIVE_STATUSES.has(project.status) : false;
  const isExporting = project?.status === "exporting";

  return (
    <div className="min-h-screen bg-zinc-100 py-10">
      <div className="mx-auto max-w-3xl px-4">
        <h1 className="mb-1 text-2xl font-semibold text-zinc-900">Video Cleaner</h1>
        <p className="mb-6 text-sm text-zinc-500">
          Fully local filler-word removal — nothing leaves your Mac.
        </p>

        <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2">
          <label className="flex items-center gap-2 text-sm text-zinc-600">
            Language
            <select
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              disabled={busy || isProcessing}
              className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm text-zinc-800 disabled:opacity-50"
            >
              {SUPPORTED_LANGUAGES.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.label}
                </option>
              ))}
            </select>
          </label>
          <PausePresetSelect
            value={pausePreset}
            onChange={changePausePreset}
            disabled={busy || isProcessing}
          />
          <AlignerSelect
            value={aligner}
            onChange={setAligner}
            capabilities={capabilities}
            disabled={busy || isProcessing}
          />
        </div>

        <Uploader onFileSelected={handleFile} disabled={busy || isProcessing} />

        {project && (
          <div className="mt-4 rounded-lg border border-zinc-200 bg-white p-4">
            <div className="mb-2 flex items-center gap-2 font-medium text-zinc-800">
              {project.original_filename}
              {project.language && (
                <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-normal text-zinc-500">
                  {SUPPORTED_LANGUAGES.find((l) => l.code === project.language)?.label ?? project.language}
                </span>
              )}
            </div>
            <ProgressBar status={project.status} />
          </div>
        )}

        {error && (
          <div className="mt-4 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
            {error}
          </div>
        )}

        {transcript && (
          <div className="mt-6 grid gap-6">
            <div>
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-medium text-zinc-800">Transcript</h2>
                <TimingStatus
                  transcript={transcript}
                  capabilities={capabilities}
                  disabled={busy || isProcessing}
                  onRealign={handleRealign}
                />
              </div>
              <TranscriptView
                transcript={transcript}
                edits={edits}
                onToggleEdit={(edit) => toggleEdit(edit.id)}
                onManualSelect={addManualEdit}
                onReleaseManualWord={undoManualWord}
                onRenameWord={renameWord}
              />
            </div>

            <RetakeGroups edits={edits} onChooseTake={chooseTake} onKeepLastTakes={keepLastTakes} />

            <EditsList
              edits={edits}
              onToggle={toggleEdit}
              onRemove={removeEdit}
              onSelectAll={() => setAll(true)}
              onDeselectAll={() => setAll(false)}
            />

            <label className="flex items-center gap-2 text-sm text-zinc-600">
              <input
                type="checkbox"
                checked={fastExport}
                onChange={(e) => setFastExport(e.target.checked)}
                className="h-4 w-4"
              />
              Fast export (stream-copy segments near a keyframe — quicker, falls back
              automatically if it can&apos;t splice cleanly)
            </label>

            <div className="flex flex-wrap items-center gap-3">
              <button
                onClick={handlePreview}
                disabled={busy}
                className="rounded-lg border border-zinc-300 bg-white px-4 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
              >
                {previewLoading ? "Generating preview…" : "Preview"}
              </button>
              <button
                onClick={handleExport}
                disabled={busy}
                className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {isExporting ? "Exporting…" : "Export Video"}
              </button>
              {project && (
                <>
                  <span className="text-zinc-300">|</span>
                  <a
                    href={subtitlesUrl(project.id, "srt")}
                    download={`${project.original_filename}.srt`}
                    className="text-sm text-blue-600 hover:underline"
                  >
                    Download .srt
                  </a>
                  <a
                    href={subtitlesUrl(project.id, "vtt")}
                    download={`${project.original_filename}.vtt`}
                    className="text-sm text-blue-600 hover:underline"
                  >
                    Download .vtt
                  </a>
                </>
              )}
            </div>

            {previewUrl && (
              <div>
                <h3 className="mb-2 font-medium text-zinc-800">Preview</h3>
                <video src={previewUrl} controls className="w-full rounded-lg border border-zinc-200" />
              </div>
            )}

            {project?.status === "completed" && project.export_path && (
              <div
                ref={exportPanelRef}
                className="rounded-lg border-2 border-green-400 bg-green-50 p-4 text-sm text-green-900 shadow-sm"
              >
                <div className="flex items-center gap-2 text-base font-semibold">
                  <span className="text-green-600">✓</span> Export complete
                </div>
                <div className="mt-1 break-all font-mono text-xs text-green-800">
                  {project.export_path}
                </div>
                <div className="mt-3">
                  <video
                    src={mediaUrl(project.export_path, "exports")}
                    controls
                    className="w-full rounded-lg border border-zinc-200"
                  />
                </div>
              </div>
            )}
          </div>
        )}

        <ProjectHistory
          refreshSignal={historyRefresh}
          currentProjectId={project?.id ?? null}
          onOpen={openProject}
          onDeleted={handleProjectDeleted}
        />
      </div>
    </div>
  );
}

function PausePresetSelect({
  value,
  onChange,
  disabled,
}: {
  value: PausePreset;
  onChange: (preset: PausePreset) => void;
  disabled?: boolean;
}) {
  const current = PAUSE_PRESETS.find((p) => p.value === value);
  return (
    <label className="flex items-center gap-2 text-sm text-zinc-600" title={current?.hint}>
      Pauses
      <select
        value={value}
        onChange={(e) => onChange(e.target.value as PausePreset)}
        disabled={disabled}
        className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm text-zinc-800 disabled:opacity-50"
      >
        {PAUSE_PRESETS.map((p) => (
          <option key={p.value} value={p.value}>
            {p.label}
          </option>
        ))}
      </select>
      <span className="text-xs text-zinc-400">{current?.hint}</span>
    </label>
  );
}

const ALIGNER_OPTIONS: { value: AlignerChoice; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "mfa", label: "MFA (precise)" },
  { value: "none", label: "Whisper only" },
];

function AlignerSelect({
  value,
  onChange,
  capabilities,
  disabled,
}: {
  value: AlignerChoice;
  onChange: (choice: AlignerChoice) => void;
  capabilities: Capabilities | null;
  disabled?: boolean;
}) {
  const mfa = capabilities?.mfa;
  const hint = !mfa
    ? ""
    : !mfa.available
      ? mfa.reason ?? "MFA unavailable"
      : value === "none"
        ? "Keep the transcriber's own word timing"
        : `MFA ${mfa.version ?? ""} — ${mfa.languages.join(", ")}`.trim();
  return (
    <label className="flex items-center gap-2 text-sm text-zinc-600" title={hint}>
      Word timing
      <select
        value={value}
        onChange={(e) => onChange(e.target.value as AlignerChoice)}
        disabled={disabled}
        className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm text-zinc-800 disabled:opacity-50"
      >
        {ALIGNER_OPTIONS.map((o) => (
          <option key={o.value} value={o.value} disabled={o.value === "mfa" && mfa?.available === false}>
            {o.label}
          </option>
        ))}
      </select>
      {mfa && (
        <span className={`text-xs ${mfa.available ? "text-emerald-600" : "text-zinc-400"}`}>
          {mfa.available ? "MFA ready" : "MFA not installed"}
        </span>
      )}
    </label>
  );
}

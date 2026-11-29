import { AlignerChoice, Capabilities, Edit, PausePreset, Project, Transcript } from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? detail;
    } catch {
      // ignore
    }
    throw new Error(detail || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export async function listProjects(): Promise<Project[]> {
  const res = await fetch(`${API_BASE}/api/projects`);
  return handle<Project[]>(res);
}

export async function createProject(name: string): Promise<Project> {
  const res = await fetch(`${API_BASE}/api/projects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  return handle<Project>(res);
}

export async function uploadVideo(projectId: string, file: File): Promise<Project> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/video`, {
    method: "POST",
    body: form,
  });
  return handle<Project>(res);
}

export async function startTranscription(
  projectId: string,
  options: { language?: string; pausePreset?: PausePreset; aligner?: AlignerChoice } = {}
): Promise<void> {
  const body: Record<string, string> = {};
  if (options.language) body.language = options.language;
  if (options.pausePreset) body.pause_preset = options.pausePreset;
  if (options.aligner) body.aligner = options.aligner;
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/transcribe`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  await handle(res);
}

export async function redetectPauses(
  projectId: string,
  pausePreset: PausePreset
): Promise<{ edits: Edit[] }> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/pauses`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pause_preset: pausePreset }),
  });
  return handle(res);
}

export async function getCapabilities(): Promise<Capabilities> {
  const res = await fetch(`${API_BASE}/api/system/capabilities`);
  return handle<Capabilities>(res);
}

/** Re-time the existing transcript with MFA; detected edits are rebuilt, manual cuts kept. */
export async function realignTranscript(projectId: string, pausePreset?: PausePreset): Promise<void> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/align`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(pausePreset ? { pause_preset: pausePreset } : {}),
  });
  await handle(res);
}

export async function getProject(projectId: string): Promise<Project> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}`);
  return handle<Project>(res);
}

export async function getTranscript(
  projectId: string
): Promise<{ transcript: Transcript; edits: Edit[] }> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/transcript`);
  return handle(res);
}

export async function updateEdits(projectId: string, edits: Edit[]): Promise<{ edits: Edit[] }> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/edits`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ edits }),
  });
  return handle(res);
}

export async function updateTranscript(
  projectId: string,
  transcript: Transcript
): Promise<{ transcript: Transcript }> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/transcript`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ transcript }),
  });
  return handle(res);
}

export async function requestPreview(
  projectId: string,
  options?: { fast_export?: boolean }
): Promise<{ preview_path: string; removed_seconds: number; cut_count: number }> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(options ?? {}),
  });
  return handle(res);
}

export async function requestExport(
  projectId: string,
  options?: { fast_export?: boolean }
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(options ?? {}),
  });
  await handle(res);
}

export async function deleteProject(projectId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}`, { method: "DELETE" });
  await handle(res);
}

export function subtitlesUrl(projectId: string, format: "srt" | "vtt"): string {
  return `${API_BASE}/api/projects/${projectId}/subtitles?format=${format}`;
}

export function mediaUrl(absolutePath: string, kind: "projects" | "exports"): string {
  // Backend serves data/projects and data/exports as static roots; convert an
  // absolute filesystem path into a URL by stripping down to the relevant suffix.
  const marker = kind === "projects" ? "/data/projects/" : "/data/exports/";
  const idx = absolutePath.indexOf(marker);
  const relative = idx >= 0 ? absolutePath.slice(idx + marker.length) : absolutePath;
  return `${API_BASE}/media/${kind}/${relative}`;
}

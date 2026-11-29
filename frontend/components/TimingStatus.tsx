"use client";

import { ALIGNMENT_LABELS, Capabilities, Transcript } from "@/lib/types";

interface Props {
  transcript: Transcript;
  capabilities: Capabilities | null;
  disabled?: boolean;
  onRealign: () => void;
}

/** Shows which aligner timed the words, and offers an MFA re-align when it would help. */
export default function TimingStatus({ transcript, capabilities, disabled, onRealign }: Props) {
  const words = transcript.segments.flatMap((s) => s.words);
  const timed = words.filter((w) => w.start != null && w.end != null && w.aligned).length;
  const info = transcript.alignment ? ALIGNMENT_LABELS[transcript.alignment] : undefined;

  const mfa = capabilities?.mfa;
  const canRealign =
    !!mfa?.available &&
    transcript.alignment !== "mfa" &&
    mfa.languages.includes((transcript.language ?? "").toLowerCase());

  const failed = !!transcript.alignment_note && transcript.alignment !== "mfa";
  const badgeClass =
    transcript.alignment === "mfa"
      ? "bg-emerald-100 text-emerald-700"
      : failed
        ? "bg-amber-100 text-amber-800"
        : "bg-zinc-100 text-zinc-600";

  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <span
        className={`rounded-full px-2 py-0.5 font-medium ${badgeClass}`}
        title={[info?.hint, transcript.alignment_note].filter(Boolean).join("\n")}
      >
        {failed && "⚠ "}
        {info?.label ?? "Timing: unknown"}
      </span>
      <span className="text-zinc-400" title="Words with a usable timestamp (only these can be cut)">
        {timed}/{words.length} words timed
      </span>
      {canRealign && (
        <button
          onClick={onRealign}
          disabled={disabled}
          className="rounded-md border border-emerald-300 bg-white px-2 py-0.5 font-medium text-emerald-700 hover:bg-emerald-50 disabled:opacity-50"
          title="Re-time every word with Montreal Forced Aligner for tighter cuts"
        >
          Re-align with MFA
        </button>
      )}
    </div>
  );
}

"use client";

import { useState, useEffect, useCallback } from "react";
import { useParams } from "next/navigation";

interface LevelResult {
  level: number;
  name: string;
  passed: boolean;
  reason: string | null;
}

interface ConjectureDetail {
  id: string;
  text: string;
  author: string | null;
  status: "pending" | "processing" | "survived" | "refuted";
  level_reached: number;
  levels: LevelResult[];
  refutation_reason: string | null;
  attack_prompt: string | null;
  created_at: string;
}

const LEVEL_NAMES: Record<number, string> = {
  0: "Parsing",
  1: "Triviality",
  2: "Duplicate",
  3: "Counterexample",
  4: "Semantic Attack",
};

const STATUS_CONFIG: Record<string, { label: string; border: string; text: string; bg: string }> = {
  refuted: {
    label: "REFUTED",
    border: "border-refuted",
    text: "text-refuted",
    bg: "bg-refuted/10",
  },
  survived: {
    label: "SURVIVED",
    border: "border-survived",
    text: "text-survived",
    bg: "bg-survived/10",
  },
  processing: {
    label: "PROCESSING",
    border: "border-processing",
    text: "text-processing",
    bg: "bg-processing/10",
  },
  pending: {
    label: "PENDING",
    border: "border-neutral-600",
    text: "text-neutral-400",
    bg: "bg-neutral-900",
  },
};

export default function ConjecturePage() {
  const params = useParams();
  const id = params.id as string;

  const [data, setData] = useState<ConjectureDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const fetchData = useCallback(async () => {
    try {
      const res = await fetch(`/api/conjecture/${id}`);
      if (!res.ok) {
        throw new Error(res.status === 404 ? "Conjecture not found" : `Error ${res.status}`);
      }
      const json = await res.json();
      setData(json);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load");
    }
  }, [id]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  // Auto-refresh while processing or pending
  useEffect(() => {
    if (!data) return;
    if (data.status !== "processing" && data.status !== "pending") return;

    const interval = setInterval(fetchData, 3000);
    return () => clearInterval(interval);
  }, [data, fetchData]);

  async function copyPrompt() {
    if (!data?.attack_prompt) return;
    await navigator.clipboard.writeText(data.attack_prompt);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  if (error) {
    return (
      <div className="py-24 text-center">
        <p className="text-refuted text-lg">{error}</p>
        <a href="/" className="mt-4 inline-block text-sm text-neutral-500 underline hover:text-white">
          Back to arena
        </a>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="py-24 text-center">
        <p className="text-neutral-500 animate-pulse">Loading conjecture...</p>
      </div>
    );
  }

  const statusCfg = STATUS_CONFIG[data.status];

  // Build the full 5-level timeline
  const levelMap = new Map<number, LevelResult>();
  for (const l of data.levels ?? []) {
    levelMap.set(l.level, l);
  }

  return (
    <div className="space-y-12">
      {/* Back link */}
      <a href="/" className="text-xs text-neutral-600 hover:text-white transition-colors">
        &larr; Back to arena
      </a>

      {/* Conjecture text + status */}
      <section className="space-y-6">
        <div className={`status-badge ${statusCfg.border} ${statusCfg.text} ${statusCfg.bg}`}>
          {statusCfg.label}
        </div>

        <p className="text-xl leading-relaxed text-white">
          {data.text}
        </p>

        <div className="flex items-center gap-4 text-xs text-neutral-500">
          {data.author && <span>by {data.author}</span>}
          <span>{new Date(data.created_at).toLocaleString()}</span>
          <span>ID: {data.id}</span>
        </div>
      </section>

      {/* Refutation reason (prominent) */}
      {data.status === "refuted" && data.refutation_reason && (
        <section className="border border-refuted/30 bg-refuted/5 p-6">
          <h3 className="mb-3 text-xs font-bold uppercase tracking-[0.2em] text-refuted">
            Refutation
          </h3>
          <p className="text-sm leading-relaxed text-neutral-200">
            {data.refutation_reason}
          </p>
        </section>
      )}

      {/* Level timeline */}
      <section>
        <h3 className="mb-8 text-xs font-bold uppercase tracking-[0.25em] text-neutral-500">
          Gauntlet Progress
        </h3>

        <div className="space-y-0">
          {[0, 1, 2, 3, 4].map((lvl) => {
            const result = levelMap.get(lvl);
            const name = LEVEL_NAMES[lvl];

            let state: "pass" | "fail" | "active" | "pending" = "pending";
            if (result) {
              state = result.passed ? "pass" : "fail";
            } else if (
              lvl === data.level_reached &&
              data.status === "processing"
            ) {
              state = "active";
            }

            const stateStyles = {
              pass: {
                line: "border-survived",
                dot: "border-survived bg-survived text-black",
                label: "text-survived",
                icon: "\u2713",
              },
              fail: {
                line: "border-refuted",
                dot: "border-refuted bg-refuted text-black",
                label: "text-refuted",
                icon: "\u2717",
              },
              active: {
                line: "border-processing",
                dot: "border-processing text-processing animate-pulse",
                label: "text-processing",
                icon: "\u25F7",
              },
              pending: {
                line: "border-neutral-800",
                dot: "border-neutral-800 text-neutral-700",
                label: "text-neutral-700",
                icon: String(lvl),
              },
            };

            const s = stateStyles[state];
            const isLast = lvl === 4;

            return (
              <div key={lvl} className="flex gap-6">
                {/* Vertical line + dot */}
                <div className="flex flex-col items-center">
                  <div
                    className={`flex h-10 w-10 items-center justify-center border-2 text-sm font-bold ${s.dot}`}
                  >
                    {s.icon}
                  </div>
                  {!isLast && (
                    <div className={`w-0 flex-1 border-l-2 ${s.line} min-h-[2rem]`} />
                  )}
                </div>

                {/* Content */}
                <div className="pb-8 pt-1.5">
                  <div className={`text-sm font-bold ${s.label}`}>
                    L{lvl} {name}
                  </div>
                  {result?.reason && (
                    <p className="mt-1 text-xs text-neutral-400 leading-relaxed max-w-lg">
                      {result.reason}
                    </p>
                  )}
                  {state === "active" && (
                    <p className="mt-1 text-xs text-processing animate-pulse">
                      Running...
                    </p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Attack prompt (for survived conjectures) */}
      {data.status === "survived" && data.attack_prompt && (
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-[0.25em] text-neutral-500">
              Attack Prompt
            </h3>
            <button
              onClick={copyPrompt}
              className="border border-neutral-700 px-3 py-1 text-xs text-neutral-400 transition-colors hover:border-white hover:text-white"
            >
              {copied ? "COPIED" : "COPY PROMPT"}
            </button>
          </div>
          <pre className="overflow-x-auto border border-neutral-800 bg-black p-4 text-xs leading-relaxed text-neutral-300">
            {data.attack_prompt}
          </pre>
        </section>
      )}

      {/* Processing indicator */}
      {(data.status === "processing" || data.status === "pending") && (
        <div className="border border-neutral-800 p-4 text-center text-xs text-neutral-500">
          Auto-refreshing every 3 seconds...
        </div>
      )}
    </div>
  );
}

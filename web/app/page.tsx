"use client";

import { useState, useEffect, FormEvent } from "react";
import { useRouter } from "next/navigation";

interface Conjecture {
  id: string;
  text: string;
  author: string | null;
  status: "pending" | "processing" | "survived" | "refuted";
  level_reached: number;
  created_at: string;
}

const STATUS_ICON: Record<string, string> = {
  refuted: "\u2620",
  survived: "\u2655",
  processing: "\u25F7",
  pending: "\u2504",
};

const STATUS_COLOR: Record<string, string> = {
  refuted: "text-refuted",
  survived: "text-survived",
  processing: "text-processing",
  pending: "text-neutral-500",
};

function LevelDots({ reached, status }: { reached: number; status: string }) {
  return (
    <div className="flex gap-1">
      {[0, 1, 2, 3, 4].map((lvl) => {
        let cls = "level-dot-pending";
        if (lvl < reached) cls = "level-dot-pass";
        else if (lvl === reached && status === "refuted") cls = "level-dot-fail";
        else if (lvl === reached && status === "processing") cls = "level-dot-active";
        return (
          <div key={lvl} className={`level-dot ${cls}`}>
            {lvl}
          </div>
        );
      })}
    </div>
  );
}

export default function Home() {
  const router = useRouter();
  const [text, setText] = useState("");
  const [author, setAuthor] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conjectures, setConjectures] = useState<Conjecture[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchConjectures();
  }, []);

  async function fetchConjectures() {
    try {
      const res = await fetch("/api/conjectures");
      if (res.ok) {
        const data = await res.json();
        setConjectures(data);
      }
    } catch {
      // silent
    } finally {
      setLoading(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;

    setSubmitting(true);
    setError(null);

    try {
      const res = await fetch("/api/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: text.trim(),
          author: author.trim() || null,
        }),
      });

      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || `Error ${res.status}`);
      }

      const data = await res.json();
      router.push(`/conjecture/${data.id}`);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Submission failed");
    } finally {
      setSubmitting(false);
    }
  }

  function timeAgo(iso: string): string {
    const diff = Date.now() - new Date(iso).getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 1) return "just now";
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    const days = Math.floor(hrs / 24);
    return `${days}d ago`;
  }

  return (
    <div className="space-y-24">
      {/* ── Hero ── */}
      <section className="py-16 text-center">
        <h1 className="text-7xl font-extrabold tracking-tight text-white sm:text-8xl">
          REFUTE
        </h1>
        <p className="mt-6 text-lg text-neutral-400">
          Submit a conjecture. We&apos;ll try to break it.
        </p>
        <div className="mt-4 flex items-center justify-center gap-2 text-xs text-neutral-600">
          <span className="text-survived">L0</span>
          <span className="text-neutral-700">&rarr;</span>
          <span className="text-survived">L1</span>
          <span className="text-neutral-700">&rarr;</span>
          <span className="text-survived">L2</span>
          <span className="text-neutral-700">&rarr;</span>
          <span className="text-survived">L3</span>
          <span className="text-neutral-700">&rarr;</span>
          <span className="text-survived">L4</span>
          <span className="text-neutral-700">&rarr;</span>
          <span className="text-white font-bold">OPEN CONJECTURE</span>
        </div>
      </section>

      {/* ── Submit Form ── */}
      <section>
        <h2 className="mb-6 text-xs font-bold uppercase tracking-[0.25em] text-neutral-500">
          Enter the Gauntlet
        </h2>
        <form onSubmit={handleSubmit} className="space-y-4">
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="State your conjecture..."
            rows={6}
            className="w-full resize-none border border-neutral-800 bg-black px-4 py-3 text-sm text-white placeholder-neutral-600 outline-none transition-colors focus:border-neutral-500"
            required
          />
          <input
            type="text"
            value={author}
            onChange={(e) => setAuthor(e.target.value)}
            placeholder="Author (optional)"
            className="w-full border border-neutral-800 bg-black px-4 py-3 text-sm text-white placeholder-neutral-600 outline-none transition-colors focus:border-neutral-500"
          />
          {error && (
            <p className="text-sm text-refuted">{error}</p>
          )}
          <button
            type="submit"
            disabled={submitting || !text.trim()}
            className="btn-gauntlet w-full"
          >
            {submitting ? "ENTERING..." : "SUBMIT TO THE GAUNTLET"}
          </button>
        </form>
      </section>

      {/* ── Leaderboard ── */}
      <section>
        <h2 className="mb-6 text-xs font-bold uppercase tracking-[0.25em] text-neutral-500">
          Arena
        </h2>

        {loading ? (
          <p className="text-sm text-neutral-600 animate-pulse">Loading conjectures...</p>
        ) : conjectures.length === 0 ? (
          <p className="text-sm text-neutral-600">No conjectures yet. Be the first.</p>
        ) : (
          <div className="space-y-3">
            {conjectures.map((c) => (
              <a
                key={c.id}
                href={`/conjecture/${c.id}`}
                className="block border border-neutral-800 bg-black/50 p-4 transition-colors hover:border-neutral-600"
              >
                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-3 mb-2">
                      <span className={`text-xl ${STATUS_COLOR[c.status]}`}>
                        {STATUS_ICON[c.status]}
                      </span>
                      <span className="truncate text-sm text-white">
                        {c.text.length > 100
                          ? c.text.slice(0, 100) + "..."
                          : c.text}
                      </span>
                    </div>
                    <div className="flex items-center gap-4 text-xs text-neutral-500">
                      {c.author && <span>{c.author}</span>}
                      <span>{timeAgo(c.created_at)}</span>
                    </div>
                  </div>
                  <div className="flex-shrink-0">
                    <LevelDots reached={c.level_reached} status={c.status} />
                  </div>
                </div>
              </a>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

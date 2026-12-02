"use client";

import { useEffect, useRef, useState } from "react";
import { getChunk, periodLabel, type Chunk } from "../lib/api";

// The cited passage: company, period, section and a link to the filing on sec.gov. A side panel
// on wide screens, a bottom sheet on phones. It traps focus while open, closes with Escape and
// returns focus to the chip that opened it. The passage is plain text, never HTML.
export default function SourcePanel({
  chunkId,
  n,
  opener,
  onClose,
}: {
  chunkId: number;
  n: number;
  opener: HTMLElement | null;
  onClose: () => void;
}) {
  const [chunk, setChunk] = useState<Chunk | null>(null);
  const [error, setError] = useState(false);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setChunk(null);
    setError(false);
    getChunk(chunkId).then(setChunk).catch(() => setError(true));
  }, [chunkId]);

  useEffect(() => {
    panel.current?.querySelector<HTMLElement>("button")?.focus();
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "Tab" && panel.current) {
        const items = panel.current.querySelectorAll<HTMLElement>("a[href], button");
        if (!items.length) return;
        const first = items[0];
        const last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    }
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      opener?.focus();
    };
  }, [onClose, opener]);

  return (
    <div className="fixed inset-0 z-20 flex items-end justify-end bg-black/30 sm:items-stretch" onClick={onClose}>
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby="source-title"
        className="max-h-[80vh] w-full overflow-y-auto rounded-t-xl bg-white p-5 shadow-xl dark:bg-stone-900 sm:max-h-none sm:w-[28rem] sm:rounded-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <h2 id="source-title" className="font-semibold">
            Source {n}
          </h2>
          <button type="button" className="btn-ghost text-sm" onClick={onClose}>
            Close
          </button>
        </div>
        {error && <p className="mt-3 text-sm">This passage could not be loaded.</p>}
        {!error && !chunk && <div className="skeleton mt-3 h-32" />}
        {chunk && (
          <div className="mt-3 space-y-3 text-sm">
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
              <dt className="text-stone-500">Company</dt>
              <dd>{chunk.company}</dd>
              <dt className="text-stone-500">Period</dt>
              <dd>
                Fiscal {chunk.fiscal_year}, year ending {periodLabel(chunk.period_end)}
              </dd>
              <dt className="text-stone-500">Section</dt>
              <dd>
                Item {chunk.item} {chunk.item_title}
              </dd>
            </dl>
            <blockquote className="whitespace-pre-line border-l-4 border-stone-300 pl-3 leading-relaxed dark:border-stone-600">
              {chunk.text}
            </blockquote>
            <a className="link" href={chunk.url} target="_blank" rel="noopener noreferrer">
              Open the filing on sec.gov
            </a>
          </div>
        )}
      </div>
    </div>
  );
}

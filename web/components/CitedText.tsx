"use client";

import { Fragment } from "react";

// Text with its [n] markers turned into citation chips. The text is rendered as React text
// nodes, never as HTML, so nothing in an answer can inject markup.
export default function CitedText({
  text,
  chunkFor,
  onOpen,
}: {
  text: string;
  chunkFor: (n: number) => number | undefined;
  onOpen: (chunkId: number, n: number, opener: HTMLElement) => void;
}) {
  const parts = text.split(/(\[E?\d{1,2}\])/g);
  return (
    <>
      {parts.map((part, i) => {
        const m = part.match(/^\[E?(\d{1,2})\]$/);
        if (!m) return <Fragment key={i}>{part}</Fragment>;
        const n = Number(m[1]);
        const chunkId = chunkFor(n);
        return chunkId === undefined ? (
          <Fragment key={i}>{part}</Fragment>
        ) : (
          <CitationChip key={i} n={n} onClick={(el) => onOpen(chunkId, n, el)} />
        );
      })}
    </>
  );
}

export function CitationChip({ n, onClick }: { n: number; onClick: (el: HTMLElement) => void }) {
  return (
    <button
      type="button"
      className="citation"
      aria-label={`Source ${n}: open the passage`}
      onClick={(e) => onClick(e.currentTarget)}
    >
      {n}
    </button>
  );
}

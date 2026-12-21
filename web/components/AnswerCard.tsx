"use client";

import type { SingleResponse } from "../lib/api";
import CitedText, { CitationChip } from "./CitedText";

// A single-company answer with citation chips. The text is already validated by the server
// before it arrives; it only fades in. When the model listed its sources without putting [n]
// markers in the text, the chips are shown after the answer instead.
export default function AnswerCard({
  response,
  chunkFor,
  onOpen,
}: {
  response: SingleResponse;
  chunkFor: (n: number) => number | undefined;
  onOpen: (chunkId: number, n: number, opener: HTMLElement) => void;
}) {
  const inline = /\[E?\d{1,2}\]/.test(response.answer);
  return (
    <div className="fade-in space-y-2 leading-relaxed">
      <p>
        <CitedText text={response.answer} chunkFor={chunkFor} onOpen={onOpen} />
      </p>
      {!inline && response.citations.length > 0 && (
        <p className="text-sm text-stone-500">
          Sources:
          {response.citations.map((c) => (
            <CitationChip key={c.n} n={c.n} onClick={(el) => onOpen(c.chunk_id, c.n, el)} />
          ))}
        </p>
      )}
    </div>
  );
}

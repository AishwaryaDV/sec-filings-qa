"use client";

import type { CompareResponse } from "../lib/api";
import CitedText, { CitationChip } from "./CitedText";

// One column per company, one row per topic, a citation chip in each cell. Scrolls sideways on
// a phone rather than squeezing the text.
export default function CompareTable({
  response,
  names,
  chunkFor,
  numberFor,
  onOpen,
}: {
  response: CompareResponse;
  names: Record<string, string>;
  chunkFor: (n: number) => number | undefined;
  numberFor: (chunkId: number) => number | undefined;
  onOpen: (chunkId: number, n: number, opener: HTMLElement) => void;
}) {
  const tickers = Object.keys(response.rows[0]?.cells ?? {});
  return (
    <div className="fade-in space-y-3">
      <p className="leading-relaxed">{response.summary}</p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[36rem] border-collapse text-sm">
          <thead>
            <tr>
              <th scope="col" className="th w-40">Topic</th>
              {tickers.map((t) => (
                <th key={t} scope="col" className="th">{names[t] ?? t}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {response.rows.map((row) => (
              <tr key={row.topic} className="align-top">
                <th scope="row" className="td text-left font-medium">{row.topic}</th>
                {tickers.map((t) => {
                  const cell = row.cells[t];
                  const inline = /\[E?\d{1,2}\]/.test(cell.text);
                  return (
                    <td key={t} className="td">
                      <CitedText text={cell.text} chunkFor={chunkFor} onOpen={onOpen} />
                      {!inline &&
                        cell.chunk_ids.map((id) => {
                          const n = numberFor(id);
                          return n === undefined ? null : (
                            <CitationChip key={id} n={n} onClick={(el) => onOpen(id, n, el)} />
                          );
                        })}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

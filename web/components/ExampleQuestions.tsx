"use client";

import type { Example } from "../lib/api";

// Example questions. Ones already answered come straight from the store: instant and free.
export default function ExampleQuestions({ examples, onAsk }: { examples: Example[]; onAsk: (q: string) => void }) {
  if (!examples.length) return null;
  return (
    <section aria-label="Example questions" className="space-y-2">
      <h2 className="text-sm font-medium text-stone-500">Try an example</h2>
      <div className="flex flex-wrap gap-2">
        {examples.map((e) => (
          <button key={e.question} type="button" className="chip text-left" onClick={() => onAsk(e.question)}>
            {e.question}
          </button>
        ))}
      </div>
    </section>
  );
}

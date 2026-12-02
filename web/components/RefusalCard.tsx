import type { RefusalResponse } from "../lib/api";

const TITLES: Record<string, string> = {
  company_not_indexed: "Company not covered",
  year_not_indexed: "Year not covered",
  forward_looking: "No predictions",
  investment_advice: "No investment advice",
  not_in_filings: "Not in the filings",
  off_topic: "Outside what I cover",
};

// A refusal looks different from an error: an icon and a label, the fixed reason text written
// by the server (never the model), and what was searched or what is covered.
export default function RefusalCard({ response }: { response: RefusalResponse }) {
  return (
    <div role="status" className="fade-in rounded-md border border-amber-300 bg-amber-50 p-4 dark:border-amber-700 dark:bg-amber-950">
      <p className="flex items-center gap-2 font-medium">
        <span aria-hidden className="text-lg">⊘</span>
        <span>{TITLES[response.refusal_reason] ?? "Can't answer"}</span>
      </p>
      <p className="mt-1">{response.message}</p>
      {response.searched && response.searched.length > 0 && (
        <div className="mt-2 text-sm text-stone-600 dark:text-stone-400">
          <p>Sections searched:</p>
          <ul className="list-disc pl-5">
            {response.searched.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

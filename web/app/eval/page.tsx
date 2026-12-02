"use client";

import { useEffect, useState } from "react";
import { get } from "../../lib/api";

type Baselines = {
  answers: { split: string; models: string[]; prompt_hash: string; metrics: Record<string, number> } | null;
  retrieval: { split: string; searcher: string; metrics: Record<string, any> } | null;
};

const ANSWER_ROWS: [string, string][] = [
  ["answer_correctness", "Answer correctness"],
  ["numeric_exact_match", "Numeric exact match"],
  ["refusal_accuracy", "Refusal accuracy"],
];
const RETRIEVAL_ROWS: [string, string][] = [
  ["hit5", "Hit@5 (right section in the top 5)"],
  ["passage_hit", "Passage hit (the answering paragraph found)"],
  ["mrr", "MRR"],
  ["right_filing_rate", "Right filing rate"],
  ["comparison_balance", "Comparison balance"],
  ["comparison_evenness", "Comparison evenness"],
];

function Table({ title, rows, metrics }: { title: string; rows: [string, string][]; metrics: Record<string, any> }) {
  return (
    <table className="w-full max-w-xl border-collapse text-sm">
      <caption className="mb-2 text-left font-medium">{title}</caption>
      <tbody>
        {rows
          .filter(([key]) => typeof metrics[key] === "number")
          .map(([key, label]) => (
            <tr key={key}>
              <th scope="row" className="td text-left font-normal">{label}</th>
              <td className="td text-right font-mono">{(metrics[key] as number).toFixed(2)}</td>
            </tr>
          ))}
      </tbody>
    </table>
  );
}

// Read-only eval results: the committed baselines the CI gates compare against.
export default function EvalPage() {
  const [data, setData] = useState<Baselines | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    get<Baselines>("/api/eval/latest").then(setData).catch(() => setError(true));
  }, []);
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Evaluation</h1>
      <p className="max-w-2xl text-stone-500">
        Measured on 40 verified tuning questions (34 answerable, 6 that must be refused). Every
        question was checked by hand against the filing. Answers are scored by code, not by a model.
      </p>
      {error && <p>The results could not be loaded.</p>}
      {data?.answers && (
        <Table
          title={`Answers (${data.answers.split} split, ${data.answers.models.join(", ")})`}
          rows={ANSWER_ROWS}
          metrics={data.answers.metrics}
        />
      )}
      {data?.retrieval && (
        <Table title={`Search (${data.retrieval.split} split)`} rows={RETRIEVAL_ROWS} metrics={data.retrieval.metrics} />
      )}
    </div>
  );
}

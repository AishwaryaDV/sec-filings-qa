"use client";

import { useEffect, useState } from "react";
import { getHealth, type Health } from "../lib/api";

// Milestone 1 placeholder: shows that the site reaches the API and the database. The chat page
// (company chips, comparison table, source panel, refusal card) replaces it in M8.
export default function Home() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getHealth().then(setHealth).catch((e) => setError(String(e)));
  }, []);

  return (
    <section className="space-y-3">
      <h1 className="text-2xl font-semibold">Ask the annual reports</h1>
      <p className="max-w-2xl text-stone-500">
        Questions and comparisons over the 10-K filings of ten US companies, answered with
        citations to the exact passage and a link to the filing on sec.gov.
      </p>
      <div className="card text-sm">
        {error && <span className="text-red-600">API unreachable ({error})</span>}
        {!error && !health && <span className="text-stone-400">Checking the API…</span>}
        {health && (
          <span>
            API {health.status} · database {health.database.ok ? "connected" : "unavailable"} ·
            model backend {health.backend}
          </span>
        )}
      </div>
    </section>
  );
}

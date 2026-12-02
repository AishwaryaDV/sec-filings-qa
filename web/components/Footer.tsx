"use client";

import { useEffect, useState } from "react";
import { getQuota } from "../lib/api";

// The fixed not-financial-advice line (written by the UI, never the model) and the visitor's
// questions left today. The page sends a "quota" event after each question to refresh it.
export default function Footer() {
  const [left, setLeft] = useState<number | null>(null);
  useEffect(() => {
    const load = () => getQuota().then((q) => setLeft(q.left)).catch(() => setLeft(null));
    load();
    window.addEventListener("quota", load);
    return () => window.removeEventListener("quota", load);
  }, []);
  return (
    <footer className="border-t border-stone-200 py-3 text-xs text-stone-500 dark:border-stone-800">
      <div className="mx-auto flex max-w-5xl flex-wrap justify-between gap-2 px-4">
        <span>Information from public SEC filings. Not financial advice.</span>
        {left !== null && <span>Questions left today: {left}</span>}
      </div>
    </footer>
  );
}

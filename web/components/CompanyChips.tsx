"use client";

import type { Company } from "../lib/api";

// Multi-select company filter. Selected chips override the companies found in the question;
// two or more switch to comparison mode, and the page says so.
export default function CompanyChips({
  companies,
  selected,
  onChange,
}: {
  companies: Company[];
  selected: string[];
  onChange: (tickers: string[]) => void;
}) {
  function toggle(ticker: string) {
    onChange(selected.includes(ticker) ? selected.filter((t) => t !== ticker) : [...selected, ticker]);
  }
  return (
    <div role="group" aria-label="Companies" className="flex flex-wrap gap-2">
      {companies.map((c) => {
        const on = selected.includes(c.ticker);
        return (
          <button
            key={c.ticker}
            type="button"
            aria-pressed={on}
            onClick={() => toggle(c.ticker)}
            className={`chip ${on ? "chip-on" : ""}`}
            title={c.name}
          >
            {on && <span aria-hidden>✓ </span>}
            {c.short_name}
          </button>
        );
      })}
    </div>
  );
}

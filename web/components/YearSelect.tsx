"use client";

import { periodLabel, type Company, type Period } from "../lib/api";

export type YearChoice = { period: Period | null; years: number[] };

// Latest, previous, both, or one fiscal year. Labels show period end dates, because fiscal years
// end on different dates (Apple in September, Walmart in January).
export default function YearSelect({
  companies,
  selected,
  value,
  onChange,
}: {
  companies: Company[];
  selected: string[];
  value: YearChoice;
  onChange: (choice: YearChoice) => void;
}) {
  const scope = companies.filter((c) => selected.length === 0 || selected.includes(c.ticker));
  const years = new Map<number, string[]>();
  for (const c of scope) {
    for (const y of c.years) {
      years.set(y.fiscal_year, [...(years.get(y.fiscal_year) ?? []), `${c.short_name} ${periodLabel(y.period_end)}`]);
    }
  }
  const current = value.years.length ? `y${value.years[0]}` : value.period ?? "auto";
  return (
    <label className="flex min-w-0 max-w-full flex-wrap items-center gap-2 text-sm">
      <span className="text-stone-500">Period</span>
      <select
        className="field min-w-0 max-w-full py-1"
        value={current}
        onChange={(e) => {
          const v = e.target.value;
          if (v === "auto") onChange({ period: null, years: [] });
          else if (v.startsWith("y")) onChange({ period: null, years: [Number(v.slice(1))] });
          else onChange({ period: v as Period, years: [] });
        }}
      >
        <option value="auto">From the question (default: latest)</option>
        <option value="latest">Latest filing</option>
        <option value="previous">Previous filing</option>
        <option value="both">Both filings</option>
        {[...years.entries()]
          .sort((a, b) => b[0] - a[0])
          .map(([fy, ends]) => (
            <option key={fy} value={`y${fy}`} title={ends.join("; ")}>
              FY{fy}
              {scope.length === 1 ? ` (year ending ${ends[0].split(" ").slice(-3).join(" ")})` : ""}
            </option>
          ))}
      </select>
    </label>
  );
}

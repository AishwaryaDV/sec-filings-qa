import type { Calculation } from "../lib/api";

const NAMES: Record<string, string> = {
  pct_change: "Percentage change",
  ratio: "Ratio",
  difference: "Difference",
};

// The calculator's working: the formula with its inputs and result. The inputs are figures the
// server checked against the evidence.
export default function CalcBlock({ calculations }: { calculations: Calculation[] }) {
  if (!calculations.length) return null;
  return (
    <div className="space-y-1 rounded-md bg-stone-100 p-3 text-sm dark:bg-stone-800">
      {calculations.map((c, i) => (
        <p key={i}>
          <span className="font-medium">{NAMES[c.op] ?? c.op}:</span>{" "}
          <code className="font-mono">{c.formula}</code>
        </p>
      ))}
    </div>
  );
}

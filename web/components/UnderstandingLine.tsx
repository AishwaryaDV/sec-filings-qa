import type { Understanding } from "../lib/api";

// What the app understood, shown as soon as it is known, so a wrong detection is visible.
export default function UnderstandingLine({ understanding }: { understanding: Understanding }) {
  return (
    <p className="text-sm text-stone-500">
      <span className="font-medium">Understood:</span> {understanding.line}
    </p>
  );
}

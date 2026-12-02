"use client";

import { useState } from "react";
import { sendFeedback } from "../lib/api";

// Thumbs up or down, with an optional note on thumbs down.
export default function Feedback({ answerId }: { answerId: number }) {
  const [state, setState] = useState<"idle" | "note" | "sent" | "error">("idle");
  const [note, setNote] = useState("");

  async function send(rating: "up" | "down", text?: string) {
    try {
      await sendFeedback(answerId, rating, text);
      setState("sent");
    } catch {
      setState("error");
    }
  }

  if (state === "sent") return <p className="text-sm text-stone-500">Thanks for the feedback.</p>;
  return (
    <div className="space-y-2 text-sm">
      <div className="flex items-center gap-2">
        <span className="text-stone-500">Was this helpful?</span>
        <button type="button" className="btn-ghost" aria-label="Helpful" onClick={() => send("up")}>
          👍
        </button>
        <button type="button" className="btn-ghost" aria-label="Not helpful" onClick={() => setState("note")}>
          👎
        </button>
        {state === "error" && <span>Feedback could not be sent.</span>}
      </div>
      {state === "note" && (
        <form
          className="flex flex-wrap gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            send("down", note);
          }}
        >
          <label className="sr-only" htmlFor="feedback-note">
            What was wrong? (optional)
          </label>
          <input
            id="feedback-note"
            className="field min-w-0 flex-1"
            placeholder="What was wrong? (optional)"
            maxLength={1000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <button type="submit" className="btn">
            Send
          </button>
        </form>
      )}
    </div>
  );
}

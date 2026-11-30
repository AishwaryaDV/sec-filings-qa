// Thin client for the FastAPI backend (copied from Project A). The base URL comes from the
// environment so one build can point at localhost in dev and the real host in production.
export const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Health = {
  status: "ok" | "degraded";
  backend: string;
  llm_ready: boolean;
  database: { ok: boolean; pgvector?: string; error?: string };
};

export async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${path} -> ${res.status}`);
  return res.json() as Promise<T>;
}

export const getHealth = () => get<Health>("/api/health");

// Reads a server-sent-event response, yielding {event, data} as each event arrives. Used by
// POST /api/ask (M8); a 429 is yielded as a "limit" event so the page can show the daily-limit
// state instead of an error.
export async function* readEvents(res: Response): AsyncGenerator<{ event: string; data: any }> {
  if (res.status === 429) {
    yield { event: "limit", data: await res.json() };
    return;
  }
  if (!res.ok || !res.body) throw new Error(`request -> ${res.status}`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() ?? "";
    for (const chunk of chunks) {
      const event = chunk.match(/event: (.*)/)?.[1];
      const dataLine = chunk.match(/data: (.*)/)?.[1];
      if (event && dataLine) yield { event, data: JSON.parse(dataLine) };
    }
  }
}

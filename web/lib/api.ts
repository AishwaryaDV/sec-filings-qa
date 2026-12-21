// Thin client for the FastAPI backend. The base URL comes from the environment at build time.
// Unset, a production build calls its own origin (nginx serves site and API on one domain) and
// development calls the API on localhost:8000.
export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ??
  (process.env.NODE_ENV === "production" ? "" : "http://localhost:8000");

export type Health = {
  status: "ok" | "degraded";
  backend: string;
  llm_ready: boolean;
  database: { ok: boolean; pgvector?: string; error?: string };
};

export type Company = {
  ticker: string;
  name: string;
  short_name: string;
  pair: string;
  years: { fiscal_year: number; period_end: string }[];
};

export type Period = "latest" | "previous" | "both";

export type Understanding = {
  companies: string[];
  periods: { ticker: string; fiscal_year: number; period_end: string }[];
  items: string[];
  intent: "single" | "compare" | "numeric" | "other";
  line: string;
};

export type EvidenceItem = { n: number; chunk_id: number; label: string; ticker: string; item: string };

export type Calculation = { op: string; a: string; b: string; result: string; formula: string };

export type SingleResponse = {
  answerable: true;
  answer: string;
  citations: { n: number; chunk_id: number }[];
  refusal_reason: null;
  calculations: Calculation[];
};

export type CompareResponse = {
  answerable: true;
  summary: string;
  rows: { topic: string; cells: Record<string, { text: string; chunk_ids: number[] }> }[];
  refusal_reason: null;
  calculations: Calculation[];
};

export type RefusalResponse = {
  answerable: false;
  refusal_reason: string;
  message: string;
  searched?: string[];
};

export type AnswerResponse = SingleResponse | CompareResponse | RefusalResponse;

export type Final = { answer_id: number | null; response: AnswerResponse; calculations: Calculation[] };

export type Chunk = {
  chunk_id: number;
  label: string;
  ticker: string;
  company: string;
  fiscal_year: number;
  item: string;
  item_title: string;
  period_end: string;
  url: string;
  text: string;
};

export type Example = { question: string; cached: boolean; answer_id: number | null };

export async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${path} -> ${res.status}`);
  return res.json() as Promise<T>;
}

export const getHealth = () => get<Health>("/api/health");
export const getCompanies = () => get<{ companies: Company[] }>("/api/companies");
export const getExamples = () => get<{ examples: Example[] }>("/api/examples");
export const getChunk = (id: number) => get<Chunk>(`/api/chunks/${id}`);
export const getQuota = () => get<{ left: number; cap: number }>("/api/quota");

export async function sendFeedback(answerId: number, rating: "up" | "down", note?: string) {
  const res = await fetch(`${API_BASE}/api/feedback`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ answer_id: answerId, rating, note: note || null }),
  });
  if (!res.ok) throw new Error(`feedback -> ${res.status}`);
}

export function ask(question: string, companies: string[], years: number[], period: Period | null) {
  return fetch(`${API_BASE}/api/ask`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      question,
      companies: companies.length ? companies : null,
      years: years.length ? years : null,
      period,
    }),
  });
}

// Reads a server-sent-event response, yielding {event, data} as each event arrives. A 429 is
// yielded as a "limit" event and a 422 as "invalid", so the page can show those states instead of
// a generic error.
export async function* readEvents(res: Response): AsyncGenerator<{ event: string; data: any }> {
  if (res.status === 429) {
    yield { event: "limit", data: await res.json() };
    return;
  }
  if (res.status === 422) {
    const body = await res.json();
    yield { event: "invalid", data: { message: typeof body.detail === "string" ? body.detail : "That question can't be sent." } };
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

// "2025-12-31" -> "Dec 31 2025", as in the understanding line.
export function periodLabel(isoDate: string): string {
  const d = new Date(`${isoDate}T00:00:00Z`);
  const month = d.toLocaleString("en-US", { month: "short", timeZone: "UTC" });
  return `${month} ${d.getUTCDate()} ${d.getUTCFullYear()}`;
}

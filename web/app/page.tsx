"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import AnswerCard from "../components/AnswerCard";
import CalcBlock from "../components/CalcBlock";
import CompanyChips from "../components/CompanyChips";
import CompareTable from "../components/CompareTable";
import ExampleQuestions from "../components/ExampleQuestions";
import Feedback from "../components/Feedback";
import RefusalCard from "../components/RefusalCard";
import SourcePanel from "../components/SourcePanel";
import UnderstandingLine from "../components/UnderstandingLine";
import YearSelect, { type YearChoice } from "../components/YearSelect";
import {
  ask,
  getCompanies,
  getExamples,
  readEvents,
  type Company,
  type CompareResponse,
  type EvidenceItem,
  type Example,
  type Final,
  type SingleResponse,
  type Understanding,
} from "../lib/api";

type Status = "empty" | "loading" | "done" | "error" | "limit" | "invalid";

export default function Home() {
  const [companies, setCompanies] = useState<Company[]>([]);
  const [examples, setExamples] = useState<Example[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [yearChoice, setYearChoice] = useState<YearChoice>({ period: null, years: [] });
  const [question, setQuestion] = useState("");
  const [asked, setAsked] = useState("");
  const [status, setStatus] = useState<Status>("empty");
  const [message, setMessage] = useState("");
  const [understanding, setUnderstanding] = useState<Understanding | null>(null);
  const [evidence, setEvidence] = useState<EvidenceItem[]>([]);
  const [final, setFinal] = useState<Final | null>(null);
  const [source, setSource] = useState<{ chunkId: number; n: number; opener: HTMLElement | null } | null>(null);
  const [online, setOnline] = useState(true);
  const lastAsk = useRef<string>("");

  useEffect(() => {
    getCompanies().then((r) => setCompanies(r.companies)).catch(() => setCompanies([]));
    getExamples().then((r) => setExamples(r.examples)).catch(() => setExamples([]));
    const update = () => setOnline(navigator.onLine);
    update();
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);

  const names = Object.fromEntries(companies.map((c) => [c.ticker, c.short_name]));
  const chunkFor = (n: number) => evidence.find((e) => e.n === n)?.chunk_id;
  const numberFor = (chunkId: number) => evidence.find((e) => e.chunk_id === chunkId)?.n;
  const closeSource = useCallback(() => setSource(null), []);
  const openSource = useCallback(
    (chunkId: number, n: number, opener: HTMLElement) => setSource({ chunkId, n, opener }),
    [],
  );

  async function submit(text: string) {
    const q = text.trim();
    if (!q || status === "loading") return;
    lastAsk.current = q;
    setAsked(q);
    setStatus("loading");
    setUnderstanding(null);
    setEvidence([]);
    setFinal(null);
    setMessage("");
    let settled = false; // a final, limit, invalid or error event arrived
    try {
      const res = await ask(q, selected, yearChoice.years, yearChoice.period);
      for await (const { event, data } of readEvents(res)) {
        if (event !== "understanding" && event !== "evidence") settled = true;
        if (event === "understanding") setUnderstanding(data);
        else if (event === "evidence") setEvidence(data.items);
        else if (event === "final") {
          setFinal(data);
          setStatus("done");
        } else if (event === "limit") {
          setMessage(data.message);
          setStatus("limit");
        } else if (event === "invalid") {
          setMessage(data.message);
          setStatus("invalid");
        } else if (event === "error") {
          setMessage(data.message);
          setStatus("error");
        }
      }
      if (!settled) {
        // The connection closed before an answer or an error (a timeout or a restart).
        setMessage("The answer was cut off. Try again.");
        setStatus("error");
      }
    } catch {
      setMessage(navigator.onLine ? "The service could not be reached." : "You are offline.");
      setStatus("error");
    } finally {
      window.dispatchEvent(new Event("quota"));
    }
  }

  const response = final?.response;
  const compareMode = selected.length >= 2;

  return (
    <div className="space-y-6">
      <section className="space-y-3">
        <h1 className="text-2xl font-semibold">Ask the annual reports</h1>
        <p className="max-w-2xl text-stone-500">
          Questions and comparisons over the 10-K filings of ten US companies, answered with citations
          to the exact passage and a link to the filing on sec.gov.
        </p>
        {!online && (
          <p role="status" className="rounded-md bg-stone-200 p-2 text-sm dark:bg-stone-800">
            You are offline. Questions will work again when the connection is back.
          </p>
        )}
        <CompanyChips companies={companies} selected={selected} onChange={setSelected} />
        <div className="flex flex-wrap items-center gap-4 text-sm">
          <YearSelect companies={companies} selected={selected} value={yearChoice} onChange={setYearChoice} />
          <span className="text-stone-500">
            Mode:{" "}
            {compareMode
              ? `Comparison (${selected.length} chosen)`
              : selected.length === 1
                ? `Single company (${names[selected[0]] ?? selected[0]})`
                : "From the question"}
          </span>
        </div>
      </section>

      {(status === "empty" || status === "limit") && (
        <ExampleQuestions
          examples={examples}
          onAsk={(q) => {
            setQuestion(q);
            submit(q);
          }}
        />
      )}

      {status !== "empty" && (
        <section aria-live="polite" className="card space-y-4">
          <p className="font-medium">Q: {asked}</p>
          {understanding && <UnderstandingLine understanding={understanding} />}
          {status === "loading" && (
            <div aria-label="Answering" className="space-y-2">
              <div className="skeleton h-4 w-11/12" />
              <div className="skeleton h-4 w-10/12" />
              <div className="skeleton h-4 w-8/12" />
            </div>
          )}
          {status === "done" && response && !response.answerable && <RefusalCard response={response} />}
          {status === "done" && response && response.answerable && "rows" in response && (
            <CompareTable
              response={response as CompareResponse}
              names={names}
              chunkFor={chunkFor}
              numberFor={numberFor}
              onOpen={openSource}
            />
          )}
          {status === "done" && response && response.answerable && "answer" in response && (
            <AnswerCard response={response as SingleResponse} chunkFor={chunkFor} onOpen={openSource} />
          )}
          {status === "done" && final && <CalcBlock calculations={final.calculations} />}
          {status === "done" && final?.answer_id && <Feedback key={final.answer_id} answerId={final.answer_id} />}
          {status === "error" && (
            <div role="alert" className="space-y-2">
              <p>{message || "Something went wrong."}</p>
              <button type="button" className="btn" onClick={() => submit(lastAsk.current)}>
                Try again
              </button>
            </div>
          )}
          {status === "invalid" && <p role="alert">{message}</p>}
          {status === "limit" && (
            <div role="status" className="space-y-1">
              <p className="font-medium">Daily limit reached</p>
              <p>{message}</p>
            </div>
          )}
        </section>
      )}

      <form
        className="sticky bottom-0 flex gap-2 bg-stone-50 py-3 dark:bg-stone-950"
        onSubmit={(e) => {
          e.preventDefault();
          submit(question);
        }}
      >
        <label htmlFor="question" className="sr-only">
          Your question
        </label>
        <input
          id="question"
          className="field min-w-0 flex-1"
          placeholder="Ask a question, e.g. Compare Nike and Under Armour on supply chain risk"
          maxLength={500}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button type="submit" className="btn" disabled={status === "loading" || !question.trim()}>
          Ask
        </button>
      </form>

      {source && <SourcePanel chunkId={source.chunkId} n={source.n} opener={source.opener} onClose={closeSource} />}
    </div>
  );
}

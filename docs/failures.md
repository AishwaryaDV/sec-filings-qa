# Failures

Written up as they are found (brief: Failure write-up). Five go into the README at the end.

## 1. "segment" sends a Model e question to the wrong section (retrieval, holdout)

- **Question (auto-s4):** "How did Ford's Model e electric vehicle segment perform in 2024?"
- **What happened:** the word "segment" is an Item 1 hint in the brief's table, so the search
  was limited to Item 1 (Business), which describes the Model e segment. The results it should
  report (wholesales down 9%, revenue down 35%, EBIT loss of $5,076 million) are in Item 7 (MD&A).
  All six chunks came from Ford's FY2024 Item 1; Hit@5 missed.
- **Why it failed (understanding):** Companies: Ford · Period: year ending Dec 31 2024 ·
  Sections: Item 1 · Mode: single company. Company and year were right; the section hint was not.
  "perform" asks about results, but only words such as "revenue" or "results" point at Item 7.
- **Not fixed yet:** found on the held-back split, so changing the rule now would be tuning on it.
  Candidates for later, to be checked on tune first: treat "perform"/"performance" as an Item 7
  hint, or let a hinted search fall back to all sections when another hint word is also present.

## 2. Right section, wrong paragraph: three answerable questions refused (answers, tune)

- **Questions:** ret-s1 "Is shoplifting a risk Target worries about?", ret-s4 "What company did
  Walmart buy in fiscal 2025, and for how much?", app-s2 "What could happen to Under Armour if
  one of the stores that sells its products goes bust?"
- **What happened:** each got six chunks from the right company, year and section (Hit@5 counted
  them as hits), but none held the paragraph with the answer: the shrink/theft passage, the
  VIZIO acquisition sentence, the customer-bankruptcy passage. The model, told to use only the
  evidence, set answerable to false with not_in_filings. That is the right behaviour on the
  evidence it had.
- **Why it failed (retrieval):** the questions use different words from the filing
  ("shoplifting" vs "shrink", "buy" vs "acquisition", "goes bust" vs "bankruptcy"); the keyword
  half of the search finds nothing and the meaning half ranks other passages of the same section
  higher.
- **What changed:** a stricter retrieval metric, passage hit (0.91 on tune), so this shows up
  without a model. Possible fixes, to try on tune: more chunks per search before the token budget
  cuts them, or a reranker over the merged list (the brief's optional step).

## 3. The number check refused correct answers (answers, tune; fixed)

- **What happened:** the first tune recording refused 4 of 7 numeric questions that the model
  had answered correctly, for example "PepsiCo employed approximately 306,000 people worldwide".
- **Why it failed (validation):** the check read "December 27" as a figure 27; it treated a
  sentence without a [n] marker as citing nothing, although the answer listed its citations; and a
  table printed "in millions" holds a bare "4,235" where the answer says "$4,235 million".
- **Fix:** days of the month are skipped, unmarked sentences are checked against the listed
  citations, and a bare table figure may be in thousands, millions or billions. Numeric exact
  match went from 0.43 to 1.00 and correctness from 0.76 to 0.88, with the same model replies.

## 4. "What company did Walmart buy?" never finds the acquisition sentence (retrieval, tune; open)

- **Question (ret-s4):** "What company did Walmart buy in fiscal 2025, and for how much?"
- **What happened:** the answer, "the Walmart U.S. segment completed the acquisition of VIZIO
  Holding Corp. for net cash consideration of $1.9 billion", is one sentence in Walmart's FY2025
  Item 7. It is not in the top 40 of either half of the search, so no reranker can lift it, and
  the model correctly says the filings it was given do not answer the question.
- **Why it failed (retrieval):** "company", "buy", "much" are weak words; the glossary adds
  "acquisition" and "acquired", but Item 7 uses them dozens of times (acquisitions of property,
  of businesses in prior years), so the one sentence that matters still ranks low. The question
  embedding is closer to passages about Walmart's businesses in general.
- **Not fixed:** fixing it would need the model to rewrite the question first (one more call per
  question) or a much larger reranking pool (seconds per question on this hardware). Recorded as a
  known limit.

## 5. Replayed answers missed their cache on GitHub's machines (CI; fixed)

- **What happened:** the answer gate passed locally and failed in CI with a cache miss on
  "Compare Ford and GM on electric vehicles".
- **Why it failed (engineering):** the development machine is ARM, CI runners are x86. The
  embedding model's floating-point output differs in the last digits between the two, so two
  nearly tied passages swapped places in CI, the prompt changed, and so did its cache key.
- **Fix:** the eval questions' query vectors are computed once and committed
  (`eval/query_vectors.json`); eval runs and the CI fixture use them, so every machine sends the
  model the same prompt. Found because CI replays every recorded answer on every push.

## 6. The number check would have accepted a figure 1,000 times too large (validation; fixed)

- **What happened:** nothing wrong reached an answer, but a review found the hole. To accept
  "$4,235 million" for a table's bare "4,235", the check let a bare table figure stand for
  thousands, millions or billions, so a wrong "$4,235 billion" would also have passed.
- **Fix:** a bare table figure takes only the unit its passage declares ("in thousands"), or
  millions when none is declared (the usual 10-K table unit; a table often loses its header to the
  previous passage). A test feeds the 1,000x answer and expects it to be refused.

## 7. Comparisons on the held-back questions: 2 of 5 (answers, holdout; not tuned)

- **What happened:** on the 20 held-back questions, run once, answer correctness was 0.75
  against 0.91 on tune, and comparisons were the gap: 2 of 5. Single-company answers were 7 of 8,
  figures 3 of 3, refusals 19 of 20.
- **Why, per question:**
  - *Microsoft and AI competition (tech-c1):* Apple's column is right, but Microsoft's describes
    its AI investment and liability risks rather than the competition passage (hyperscalers,
    open-source and frontier-model providers), which the evidence did not include. A retrieval
    miss for one company of the pair.
  - *Under Armour's direct-to-consumer sales (app-c3):* Nike's column has the figures; Under
    Armour's explains the drop in total net sales and regional trends but never gives the 1.7%
    direct-to-consumer decline. A real omission.
  - *Ford and GM on recalls (auto-c2):* both columns quote the right risk factors; the answer did
    not use the expected phrases (Ford's "warranty costs" or "new model launches"). Closer to
    strict marking than a wrong answer.
- **Not changed:** the held-back questions are for measuring, not tuning. The comparison prompt
  and per-company evidence budget are the levers to try next, on tune first. The LangChain
  version scored the same 0.75 overall here, but with 0.67 on figures (against 1.00) and half its
  passages from the wrong company or year (0.50 against 1.00).

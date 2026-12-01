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

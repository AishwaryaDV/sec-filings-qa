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

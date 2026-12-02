# Load test

Run with `scripts/load_test.py` against the API on the development machine (3 ARM cores, 22 GB),
in replay mode, so model replies come from the recorded cache and the test measures the app's own
work: understanding, embedding the question, search, validation and the database. A second run
used a stand-in model that takes 5 seconds per reply, to see how waiting on the model behaves.

| Scenario | Requests | At once | Result |
|---|---|---|---|
| Refusals decided in code | 50 | 20 | all answered; 64 per second; p95 0.42 s |
| New questions (full pipeline, replayed model) | 34 | 20 | all answered; 5.4 per second; p95 5.3 s |
| The same questions again (stored answers) | 34 | 20 | all answered; 64 per second; p95 0.42 s |
| One visitor sending 30 new questions at once | 30 | 30 | exactly 20 accepted, 10 refused with 429 |
| 30 visitors, a model that takes 5 s | 30 | 30 | all answered in 13.3 s (one model call each), not 150 s |

What it shows:

- **The daily cap holds under concurrency.** Thirty simultaneous questions from one visitor let
  exactly 20 through; the table lock in `try_record_request` prevents overshooting.
- **A single new question takes 0.15 s of the app's own time.** Under load the embedding of each
  question shares the CPU, so about 6 new questions per second is the ceiling on 3 cores. Stored
  answers and code refusals skip that work and run at about 64 per second.
- **Waiting on the model does not block other visitors.** Requests run in a thread pool, so 30
  people waiting on a slow model at the same time all finish together.
- **Found and fixed:** the first few concurrent questions could each load their own copy of the
  embedding model (about 200 MB each); loading is now locked so it happens once.

Limits for the portfolio deployment: the visitor cap (20 a day) and the global cap (150 a day,
below the model budget) bound the cost long before the server's capacity matters. The thread pool
allows 40 requests at once; each in-flight answer holds one database connection while it waits
for the model, well under Postgres's default of 100.

# Three months of green runs and no output

## What happened

Between 15 August and 12 November 2026 the curator published nothing. The scheduled workflow kept
succeeding, so nothing looked wrong from the Actions tab.

## Why

The scoring request left too little room for the model's reasoning tokens, so Groq answered HTTP 400.
The code retried with smaller inputs, gave up, logged "Skipping run" and returned exit code 0.
A failed run and a quiet news day produced the same result.

## The fix

- 12 November: more room for output, fewer candidates, and a non-zero exit when scoring fails.
- December: `score()` returns results or raises, never an empty success. A health check fails when
  nothing has been published for 5 days, and any failed workflow opens a GitHub issue.

## What to take from it

"The job ran" and "the job did its work" are different things. Monitor the output, not only the process.

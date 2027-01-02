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
  nothing has been published for 5 days, and any failed workflow is reported.

## What to take from it

"The job ran" and "the job did its work" are different things. Monitor the output, not only the process.

## It happened again

From 23 to 31 December 2026 all 21 scheduled curator runs were green, and none of them ran the curator.
A new check skipped the job when the publishing token was missing, and GitHub counts a skipped job as a
success. The health check noticed only after five days without a story.

The token check now fails the run instead of skipping it. Since January 2027 every finished run also
records its time and result in `data/status.json`, the health check fails after 24 hours without one,
and the site shows when the sources were last checked.

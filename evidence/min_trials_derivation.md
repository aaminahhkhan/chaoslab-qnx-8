# Where `min_trials = 30` comes from

`min_trials` is the number of trials per build below which ChaosLab will not call a build PASS (a FAIL stands at any
count, because one counterexample is decisive).

With zero failures in n trials, the one-sided 95% Clopper-Pearson upper bound on the true failure rate is
`1 - 0.05^(1/n)`. Computed with `host/intervals.py`:

| trials n | upper bound on failure rate (0 failures) |
|---|---|
| 10 | 25.89% |
| 12 | 22.09% |
| 30 | 9.50% |
| 59 | 4.95% |

So 30 trials without a failure supports the statement "the failure rate is at most 9.5%, at 95% confidence, for the
scenarios tried" and nothing stronger. 10 or 12 trials only support "at most 22 to 26%", which is why those runs are
smoke evidence and are INCONCLUSIVE. 59 trials would be needed to bound the rate at 5%.

Why 30 and not 59: it is the smallest round count that keeps one build under 10% while a full run of 30 trials per
build stays near 15 minutes on the shared two-vCPU guest, which keeps the check usable as a day-to-day command.
This is a declared engineering choice, not a derived safety figure, and a rules file may raise it (`[campaign]
min_trials`). It is never lowered silently: it is part of the rules file whose SHA-256 is stored with each run.
"Not a proof, no WCET claim": a PASS means no violation was observed in the trials run.

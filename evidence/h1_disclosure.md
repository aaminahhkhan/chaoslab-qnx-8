# H1 (the second target): what this evidence does and does not show

- The target, the planted bug, the candidate and the rule were all written by the ChaosLab author. "Detected 12 of 12"
  therefore shows the harness works end to end on a target that was built for it, not that it finds unknown bugs.
- H1 was tuned after a failure. In the development runs `h1_dev_probe` (a partial run, 16 of 24 rows) and
  `h1_dev_probe2` the candidate build `guard_fast` showed one false trip each (`no_false_trip` FAIL). The causes found
  were the feeder running at default priority (starved by the priority 49 hog) and `STALE_POLLS = 3` being too short
  for a 10 ms beat. The feeder priority was raised to 52 and `STALE_POLLS` set to 5; `h1_dev_probe3` was then clean.
  No limit was touched. Every development ledger is kept under `results/runs/h1_dev_*`.
- Red-first evidence is missing for the report, the timeline and the heater (H1) probe target; see `evidence/red/README.txt`.
  The red output for the first of these items is a re-run of a reflog commit, labelled as such.

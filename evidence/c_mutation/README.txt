Q3 C mutation check, run on the real QNX 8.0 guest (scripts/c_mutation_check.py).
before.json       first run: 15 mutants, 10 killed, 4 SURVIVED (C02, C03, F01, R03), 1 INVALID (F04 did not build: unused parameter under -Werror).
after.json        second run after new tests: R03 reported INFRASTRUCTURE because the fuzz verdict script crashed when the manager had died. Kept as it was.
after_r03.json    R03 alone after the verdict script was fixed (host tests first): KILLED.
after_final.json  full run, 16 mutants: 14 KILLED, 2 EQUIVALENT with written reasons (C02, C03), 0 survived.
Mutants cover chaoslab_cmd.h, flight_recorder.h, trial_deadline.h and chaoslab_rm.c. The supervisor mutants (safety_supervisor.c, supervision.h) were run separately, see below.
supervisor_first_run.json   first run of 5 supervisor mutants (S01 to S05, scripts/test_phase_b_independent.sh): 1 KILLED, 4 INFRASTRUCTURE, because a failing audit exits with status 2 and the runner expected 1. Kept as it was (red: evidence/red/supervisor_mutants_red.txt).
supervisor_after_fix.json   same 5 mutants after the runner fix (host tests first): 5 of 5 KILLED, unmutated baseline passed. Not covered: the injector-lease branch, the heartbeat-frame validity checks and supervision_parse_id (the independent-service script has no injector and sends only well-formed frames); these need their own tests.

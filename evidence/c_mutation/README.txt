Q3 C mutation check, run on the real QNX 8.0 guest (scripts/c_mutation_check.py).
before.json       first run: 15 mutants, 10 killed, 4 SURVIVED (C02, C03, F01, R03), 1 INVALID (F04 did not build: unused parameter under -Werror).
after.json        second run after new tests: R03 reported INFRASTRUCTURE because the fuzz verdict script crashed when the manager had died. Kept as it was.
after_r03.json    R03 alone after the verdict script was fixed (host tests first): KILLED.
after_final.json  full run, 16 mutants: 14 KILLED, 2 EQUIVALENT with written reasons (C02, C03), 0 survived.
Mutants cover chaoslab_cmd.h, flight_recorder.h, trial_deadline.h and chaoslab_rm.c. There are no mutants in safety_supervisor.c or
supervision.h: their guest tests are the long phase B scripts, which this run did not use.

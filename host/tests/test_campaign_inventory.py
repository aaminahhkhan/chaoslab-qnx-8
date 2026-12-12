import unittest

from campaign_inventory import match_plan


class CampaignInventory(unittest.TestCase):
    def setUp(self):
        self.cases = [("freeze", "none", 125), ("kill", "p49", 950)]
        self.rows = [dict(scenario_id=i, build=b, fault=f, load=load, jitter_us=j)
                     for b in ("motor_buggy", "motor_fixed") for i, (f, load, j) in enumerate(self.cases)]

    def test_all_attempts_in_plan_order(self):
        match_plan(self.cases, self.rows)

    def test_no_missing_duplicate_swapped_or_relabeled_trials(self):
        wrong = [*self.rows[:-1], {**self.rows[-1], "jitter_us": 951}]
        for bad in ([], self.rows[:-1], self.rows + self.rows[:1], self.rows[::-1], wrong):
            with self.subTest(rows=bad), self.assertRaises(ValueError):
                match_plan(self.cases, bad)

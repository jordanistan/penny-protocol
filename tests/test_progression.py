import sys
import unittest
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import progression  # noqa: E402

T = "2026-12-12T12:00:00+00:00"


def decision(**payload):
    return {"kind": "decision", "payload": payload}


class LevelTests(unittest.TestCase):
    def test_thresholds_and_unlocks(self):
        self.assertEqual(progression.level_for("100")["name"], "The Garage")
        self.assertEqual(progression.level_for("249.99")["next"], {"name": "The Startup", "at": "250"})
        startup = progression.level_for("250")
        self.assertEqual(startup["name"], "The Startup")
        self.assertIn("research lab", startup["unlocked"])
        self.assertIsNone(progression.level_for("1000000")["next"])


class AchievementTests(unittest.TestCase):
    def state(self, equity="100", peak="100"):
        return {"equity": equity, "peak": peak}

    def test_outage_and_first_trade_and_no_reward_for_trade_count(self):
        p = progression.new_progress()
        earned = progression.update(p, [decision(outcome="ABSTAIN", reason="feed unavailable")], self.state(), T)
        self.assertIn(("achievement", "Honest Outage"), earned)
        for _ in range(50):
            progression.update(p, [{"kind": "fill", "payload": {}}], self.state(), T)
        self.assertIn("first_paper_trade", p["achievements"])
        self.assertEqual(set(p["achievements"]), {"honest_outage", "first_paper_trade"})

    def test_patience_rewards_not_trading(self):
        p = progression.new_progress()
        for _ in range(999):
            progression.update(p, [], self.state(), T)
        self.assertNotIn("patience", p["achievements"])
        progression.update(p, [], self.state(), T)
        self.assertIn("patience", p["achievements"])

    def test_guardian_counts_only_entry_rejections(self):
        p = progression.new_progress()
        for _ in range(100):
            progression.update(p, [decision(outcome="ABSTAIN", coin="BTC-USD", reason="position limit"),
                                   decision(outcome="ABSTAIN", coin="BTC-USD", intended="SELL", reason="x"),
                                   decision(outcome="ABSTAIN", reason="no eligible entry candidate")],
                               self.state(), T)
        self.assertEqual(p["rejections"], 100)
        self.assertIn("guardians_watch", p["achievements"])

    def test_day_long_discipline_and_benchmark(self):
        p = progression.new_progress()
        for _ in range(2880):
            earned = progression.update(p, [], self.state("101", "103"), T, benchmark_equity="99")
        self.assertTrue({"first_day", "capital_preserved", "steady_hands", "benchmark_beater"} <= set(p["achievements"]))
        q = progression.new_progress()
        progression.update(q, [], self.state("90", "100"), T)
        for _ in range(2880):
            progression.update(q, [], self.state("110", "110"), T, benchmark_equity="120")
        self.assertNotIn("steady_hands", q["achievements"])
        self.assertNotIn("benchmark_beater", q["achievements"])

    def test_level_up_once_and_never_lost(self):
        p = progression.new_progress()
        self.assertIn(("level", "The Startup"), progression.update(p, [], self.state("260", "260"), T))
        self.assertEqual(progression.update(p, [], self.state("120", "260"), T), [])
        self.assertEqual(progression.summary(p, "260")["level"]["name"], "The Startup")

    def test_summary_lists_all_achievements(self):
        s = progression.summary(progression.new_progress(), "100")
        self.assertEqual(len(s["achievements"]), len(progression.ACHIEVEMENTS))
        self.assertTrue(all(a["earned_at"] is None for a in s["achievements"]))


if __name__ == "__main__":
    unittest.main()

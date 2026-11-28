# -*- coding: utf-8 -*-
"""Tests for scripts/next_batch_ids.py: the ratio interleave and the --all mode (SPEC amendment 16)."""
import importlib.util
import unittest
from collections import Counter
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "next_batch_ids.py"
spec = importlib.util.spec_from_file_location("next_batch_ids", SCRIPT)
nbi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nbi)

SLOT = "2026-12-01T07:30:00Z"


def pool(prefix, count):
    return [(f"{prefix}{i:03d}", SLOT) for i in range(count)]


class FillTests(unittest.TestCase):
    def test_slot_cap_stops_at_the_cap_by_default(self):
        got = nbi.fill(pool("E", 150), pool("A", 150), 1000, Counter(), 2 / 3)
        self.assertEqual(len(got), nbi.SLOT_CAP)

    def test_no_cap_takes_everyone(self):
        got = nbi.fill(pool("E", 150), pool("A", 150), 1000, Counter(), 2 / 3, cap=None)
        self.assertEqual(len(got), 300)

    def test_ratio_is_two_pure_per_environmental_while_both_last(self):
        got = nbi.fill(pool("E", 100), pool("A", 100), 90, Counter(), 2 / 3, cap=None)
        self.assertEqual(sum(i.startswith("A") for i in got), 60)

    def test_short_track_is_topped_up_from_the_other(self):
        got = nbi.fill(pool("E", 2), pool("A", 50), 52, Counter(), 2 / 3, cap=None)
        self.assertEqual(len(got), 52)


class OrderAllTests(unittest.TestCase):
    def test_order_all_keeps_priority_and_ignores_windows(self):
        cands = [((1, 0, 5, 1, "P3"), "P3", None, None), ((0, 0, 9, 1, "P1"), "P1", None, None),
                 ((0, 0, 1, 1, "P2"), "P2", None, None)]
        profs = {"P1": {"track": "env"}, "P2": {"track": "pure_ml"}, "P3": {"track": "pure_ml"}}
        self.assertEqual(nbi.order_all(sorted(cands, key=lambda c: c[0]), profs, 2 / 3), ["P2", "P1", "P3"])


if __name__ == "__main__":
    unittest.main()

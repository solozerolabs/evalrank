"""Design taste board invariants."""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "design-taste"
_SPEC = importlib.util.spec_from_file_location(
    "design_taste_harness", BOARD / "harness.py"
)
harness = importlib.util.module_from_spec(_SPEC)
sys.modules["design_taste_harness"] = harness
_SPEC.loader.exec_module(harness)

import math

sys.path.insert(0, str(BOARD))
import calista

sys.path.pop(0)
from unittest.mock import patch


class TasteTest(unittest.TestCase):
    def test_clear_votes_and_disjoint_pairs(self):
        seen = set()
        for a, b, x, y in harness.PAIRS:
            self.assertLess(a, b)
            self.assertFalse({a, b} & seen)
            seen.update((a, b))
            n = x + y
            self.assertLess(
                2 * sum(math.comb(n, i) for i in range(min(x, y) + 1)) / 2**n, 0.05
            )

    def test_orders_and_abstention(self):
        pairs = [
            ("a", "b", 22, 8),
            ("c", "d", 8, 22),
            ("e", "f", 22, 8),
            ("g", "h", 8, 22),
        ]
        picks = dict(a="A", b="B", c="A", d="B", e="A", f="A", g="SAME", h="A")
        with (
            patch.object(harness, "PAIRS", pairs),
            patch.object(harness, "ask", lambda m, a, b, prompt: picks[a]),
        ):
            self.assertEqual(
                harness.score(
                    "model",
                    {k: k for k in picks},
                    [(a, b, a if x > y else b) for a, b, x, y in pairs],
                    harness.PROMPT,
                )["outcomes"],
                "WLRS",
            )

    def test_published(self):
        data = json.loads((BOARD / "results.json").read_text())
        rows = data.pop("models")
        self.assertEqual(data, harness.HEADER)
        self.assertGreaterEqual(len(rows), 2)
        self.assertEqual(len({r["model"] for r in rows}), len(rows))
        for row in rows:
            self.assertEqual(len(row["outcomes"]), len(harness.PAIRS))
            self.assertFalse(set(row["outcomes"]) - set("WL?"))

    def test_rechecks_rotate_even_after_failure(self):
        arch = {"input_modalities": ["image"], "output_modalities": ["text"]}
        done = {"org/a", "org/b"}
        rows = [{"id": m, "architecture": arch, "created": 1} for m in done | {"org/c"}]
        self.assertEqual(harness.weekly_models(rows, done, 1, 0), ["org/c", "org/a"])
        self.assertEqual(harness.weekly_models(rows, done, 1, 1), ["org/c", "org/b"])

    def test_no_win_without_independent_session_support(self):
        halves = [{0: [1] * 30, 1: [0] * 30} for _ in range(2)]
        self.assertEqual(calista.select(halves), [[0, 1, 0]])
        halves[1][0] = [0] * 30
        self.assertEqual(calista.select(halves), [])

    def test_calista_publication(self):
        path = BOARD / "calista.json"
        if not path.exists():
            self.skipTest("Pending initial Calista publication")
        data = json.loads(path.read_bytes())
        rows = data.pop("models")
        self.assertEqual(data, calista.HEADER)
        self.assertGreaterEqual(len(rows), 2)
        self.assertEqual(len({r["model"] for r in rows}), len(rows))
        for row in rows:
            self.assertEqual(len(row["outcomes"]), calista.PAIR_COUNT)
            self.assertFalse(set(row["outcomes"]) - set("WLRS"))

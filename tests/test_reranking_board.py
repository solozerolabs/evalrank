"""The reranking board harness: nDCG@10, ties, the timeout fallback, the error exclusion, results."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "reranking"
_SPEC = importlib.util.spec_from_file_location("reranking_harness", BOARD / "harness.py")
harness = importlib.util.module_from_spec(_SPEC)
sys.modules["reranking_harness"] = harness
_SPEC.loader.exec_module(harness)

ITEM = {"id": "k-1", "kind": "direct", "lang": "en", "query": "q", "candidates": [0, 1, 2], "dense": [2, 0], "relevant": [2]}
PASSAGES = ["a", "b", "c"]


class ScoreTests(unittest.TestCase):
    def test_ndcg_is_linear_gain_binary_relevance_at_ten(self):
        self.assertEqual(1.0, harness.ndcg([2, 0, 1], [2]))
        self.assertEqual(0.5, harness.ndcg([0, 1, 2], [2]))
        self.assertEqual(0.0, harness.ndcg(list(range(11)) + [11], [11]))
        self.assertEqual(round((1 + 1 / 1.5849625) / (1 + 1 / 1.5849625), 4), harness.ndcg([3, 4], [3, 4]))

    def test_a_tie_keeps_the_fused_order(self):
        self.assertEqual([1, 0, 2], harness.reranked([0.5, 0.9, 0.5]))

    def test_the_served_order_fuses_the_rerankers_with_the_embeddings(self):
        # Reranker: 1, 0, 2. Dense: 2, 0. Fused (k=5): 2 = 1/8+1/6, 0 = 1/7+1/7, 1 = 1/6.
        self.assertEqual([2, 0, 1], harness.blended([0.5, 0.9, 0.1], [2, 0]))
        self.assertEqual([1, 0, 2], harness.blended([0.5, 0.9, 0.1], []))

    def test_a_reranker_that_answers_in_time_scores_the_served_order_and_its_own(self):
        with mock.patch.object(harness, "rerank", return_value=([0.1, 0.9, 0.2], 0.4)):
            row = harness.score_item("k", "m/x", ITEM, PASSAGES)
        # Alone the reranker ranks the right passage 2nd; fused with dense it is 1st.
        self.assertEqual({"id": "k-1", "seconds": 0.4, "alone": 0.6309, "ndcg": 1.0}, row)

    def test_a_slow_or_failed_call_scores_the_fused_order(self):
        with mock.patch.object(harness, "rerank", return_value=([0.1, 0.2, 0.9], 2.5)):
            row = harness.score_item("k", "m/x", ITEM, PASSAGES)
        self.assertEqual(("timeout", 0.5), (row["code"], row["ndcg"]))
        failed = urllib.error.HTTPError("u", 502, "bad", {}, None)
        with mock.patch.object(harness, "rerank", side_effect=failed):
            row = harness.score_item("k", "m/x", ITEM, PASSAGES)
        self.assertEqual(("http_502", 0.5), (row["code"], row["ndcg"]))

    def test_errors_past_a_tenth_exclude_the_row_and_timeouts_never_do(self):
        spec = {"items": [ITEM] * 10}
        slow = harness.summarize("m/x", spec, [{"id": "k-1", "ndcg": 0.5, "code": "timeout", "seconds": 3.0}] * 10)
        self.assertEqual((10, 0, False), (slow["timeouts"], slow["errors"], slow["excluded"]))
        rows = [{"id": "k-1", "ndcg": 0.5, "code": "http_502"}] * 2 + [{"id": "k-1", "ndcg": 1.0, "alone": 0.5, "seconds": 0.3}] * 8
        bad = harness.summarize("m/x", spec, rows)
        self.assertEqual((2, True, 0.9, 0.5, 0.3), (bad["errors"], bad["excluded"], bad["score"], bad["alone"], bad["seconds_p50"]))

    def test_a_model_no_longer_served_leaves_the_board(self):
        old = {"models": [{"model": "a/gone", "excluded": False, "score": 0.9}, {"model": "b/kept", "excluded": False, "score": 0.5}]}
        new = harness.merge(old, [{"model": "c/new", "excluded": False, "score": 0.7}], ["b/kept", "c/new"])
        self.assertEqual(["c/new", "b/kept"], [r["model"] for r in new["models"]])


class PublishedBoardTests(unittest.TestCase):
    def test_the_committed_board_matches_the_harness_identity(self):
        results = json.loads((BOARD / "results.json").read_text(encoding="utf-8"))
        fresh = harness.empty_results()
        for key in (*harness.IDENTITY, "object", "schema_version", "metric", "metric_direction", "datasets", "baseline"):
            self.assertEqual(fresh[key], results[key], key)
        self.assertEqual(hashlib.sha256((BOARD / "items.json").read_bytes()).hexdigest(), results["datasets"][0]["sha256"])

    def test_every_item_has_a_relevant_candidate(self):
        spec = harness.items()
        for item in spec["items"]:
            self.assertTrue(item["relevant"], item["id"])
            self.assertTrue(all(0 <= i < len(item["candidates"]) for i in item["relevant"]), item["id"])
            self.assertTrue(all(0 <= p < len(spec["passages"]) for p in item["candidates"]), item["id"])
            self.assertTrue(set(item["dense"]) <= set(range(len(item["candidates"]))), item["id"])

    def test_every_row_agrees_with_its_items(self):
        results = json.loads((BOARD / "results.json").read_text(encoding="utf-8"))
        names = [row["model"] for row in results["models"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreaterEqual(len(names), 3)
        for row in results["models"]:
            self.assertFalse(row["model"].endswith(":free"))
            self.assertEqual(row["items"], len(row["item_results"]))
            codes = [r.get("code") for r in row["item_results"]]
            self.assertEqual(row["timeouts"], codes.count("timeout"))
            self.assertEqual(row["errors"], sum(1 for c in codes if c not in (None, "timeout")))
            self.assertIs(row["excluded"], row["errors"] > harness.MAX_ERROR_SHARE * row["items"])
            self.assertAlmostEqual(row["score"], sum(r["ndcg"] for r in row["item_results"]) / row["items"], places=3)


if __name__ == "__main__":
    unittest.main()

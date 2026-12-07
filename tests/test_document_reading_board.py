"""The document-reading board harness: normalization, edit distance, page and field scoring,
billing, candidates, the request body, the refresh rule, and the committed board."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "document-reading"
_SPEC = importlib.util.spec_from_file_location("document_reading_harness", BOARD / "harness.py")
harness = importlib.util.module_from_spec(_SPEC)
sys.modules["document_reading_harness"] = harness
_SPEC.loader.exec_module(harness)


def _naive(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (ca != cb))
    return row[-1]


def _reply(text: object, *, cost: object = 0.0012, finish: str = "stop") -> dict:
    return {"choices": [{"message": {"content": text}, "finish_reason": finish}], "usage": {"cost": cost}, "provider": "P"}


PAGE = {"id": "p", "type": "receipt", "reference": "TOTAL 41.91\n\nVISA 4417", "fields": ["41.91", "4417"], "image_sha256": "0"}


class ScoringTests(unittest.TestCase):
    def test_bit_parallel_levenshtein_matches_the_textbook_dp(self):
        rng = random.Random(7)
        for _ in range(300):
            a = "".join(rng.choices("abcd", k=rng.randint(0, 90)))
            b = "".join(rng.choices("abcd", k=rng.randint(0, 90)))
            self.assertEqual(_naive(a, b), harness.levenshtein(a, b), (a, b))

    def test_layout_and_markup_never_cost_but_words_digits_and_case_do(self):
        reference = "# Statement\n\n| Date | Amount |\n| --- | --- |\n| 10/02 | 3,250.00 |"
        same = ["Statement\nDate Amount\n10/02 3,250.00", "<table><tr><td>Date</td><td>Amount</td></tr><tr><td>10/02</td><td>3,250.00</td></tr></table>\n**Statement**"]
        self.assertEqual(1.0, harness.page_score(same[0], reference))
        self.assertEqual(harness.normalize("Statement" + same[1].split("**")[0]), harness.normalize("StatementDateAmount10/023,250.00"))
        self.assertLess(harness.page_score("Statement Date Amount 10/02 3,250.09", reference), 1.0)
        self.assertLess(harness.page_score("statement date amount 10/02 3,250.00", reference), 1.0)
        self.assertEqual(harness.normalize("x = $\\frac{a}{b}$"), harness.normalize("x=\\frac {a}{b}"))
        self.assertEqual(harness.normalize("“quoted” — dash"), harness.normalize('"quoted" - dash'))
        # Inline LaTeX reads like its plain or Unicode text, as OmniDocBench's references write it.
        self.assertEqual(harness.normalize("N₂O at 25 mg kg−1, α=0.05, 90°"),
                         harness.normalize("$ \\mathrm{N_{2} O} $ at 25 mg $ \\mathrm{k g}^{-1} $, $\\alpha=0.05$, $90^{\\circ}$"))

    def test_a_page_scores_one_minus_normalized_distance_and_never_below_zero(self):
        self.assertEqual(round(1 - 1 / 4, 4), harness.page_score("abcx", "abcd"))
        self.assertEqual(0.0, harness.page_score("", "abcd"))
        self.assertEqual(0.0, harness.page_score("zzzz" * 50, "ab"))  # a repetition loop
        self.assertEqual(1.0, harness.page_score("", ""))

    def test_fields_are_found_exactly_wherever_they_are(self):
        self.assertEqual(2, harness.field_hits("Paid with VISA ****4417 total $ 41.91", ["41.91", "4417"]))
        self.assertEqual(1, harness.field_hits("TOTAL 41.97 VISA 4417", ["41.91", "4417"]))

    def test_an_invented_number_is_one_the_page_does_not_show(self):
        reference = "TOTAL\nSUBTOTAL 36.76\nalpha = $0. 0 5$"
        self.assertEqual((0, 2), harness.invented("SUBTOTAL 36.76, alpha 0.05", reference))
        # A filled-in blank, a total read through a stain and a misread digit all count.
        self.assertEqual((2, 3), harness.invented("TOTAL 38.60 SUBTOTAL 36.78 and 36.76", reference))
        self.assertEqual((0, 0), harness.invented("1. Renew registration", "Renew registration"))  # one digit is not a number

    def test_the_interval_resamples_within_each_page_type(self):
        lo, hi = harness.bootstrap_ci({"a": [1.0] * 10, "b": [0.0] * 10}, "seed")
        self.assertEqual([0.5, 0.5], [lo, hi])  # the mix of types is fixed, so no spread here
        lo, hi = harness.bootstrap_ci({"a": [0.0, 1.0] * 10}, "seed")
        self.assertTrue(lo < 0.5 < hi)

    def test_the_reference_is_the_page_text_in_reading_order(self):
        page = {"layout_dets": [
            {"category_type": "text_block", "order": 2, "text": "Second."},
            {"category_type": "header", "order": 0, "text": "Running head"},
            {"category_type": "figure", "order": 1},
            {"category_type": "text_mask", "order": 3, "text": "masked"},
            {"category_type": "table", "order": 4, "html": "<table><tr><td>a</td><td>b</td></tr><tr><td>1</td><td>2</td></tr></table>"},
            {"category_type": "equation_isolated", "order": 5, "latex": "$$E=mc^2$$"},
        ]}
        ref = harness.reference(page)
        self.assertEqual("Running head\n\nSecond.\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n$$\nE=mc^2\n$$", ref)

    def test_a_cord_reference_is_its_printed_rows_top_to_bottom_words_left_to_right(self):
        def word(text, row, x, y):
            return {"text": text, "row_id": row, "quad": {"x1": x, "y1": y, "y2": y, "y3": y + 10, "y4": y + 10}}
        truth = {"valid_line": [  # a row's words may sit in different annotated lines (name, then price)
            {"words": [word("28,000", 7, 300, 200), word("TOTAL", 7, 10, 202)]},
            {"words": [word("TEA", 3, 40, 100), word("1", 3, 10, 100), word("28,000", 9, 300, 100)]},
        ]}
        self.assertEqual("1 TEA\n28,000\nTOTAL 28,000", harness.cord_reference(truth))


class CallTests(unittest.TestCase):
    def test_the_body_sends_the_product_prompt_the_page_and_reasoning_off(self):
        model = {"id": "m/x", "supported_parameters": ["reasoning"], "reasoning": {"supported_efforts": ["high", "none"]}}
        body = harness.body(model, {"mime": "image/png", "bytes": b"\x89PNG"})
        self.assertEqual(harness.PROMPT, body["messages"][0]["content"])
        self.assertTrue(body["messages"][1]["content"][0]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual(4096, body["max_tokens"])
        self.assertEqual({"effort": "none"}, body["reasoning"])
        self.assertNotIn("reasoning", harness.body({"id": "m/y"}, {"mime": "image/png", "bytes": b""}))
        self.assertNotIn("provider", body)
        pinned = harness.body(model, {"mime": "image/png", "bytes": b""}, "DeepInfra")
        self.assertEqual({"order": ["DeepInfra"], "allow_fallbacks": False}, pinned["provider"])

    def test_an_answer_is_scored_and_billed_from_usage_cost(self):
        row = harness.outcome(PAGE, _reply("TOTAL 41.91 VISA 4417"), 1.5)
        self.assertEqual((False, 1.0, 2, 0.0012, False, "P", 0, 2),
                         (row["error"], row["score"], row["field_hits"], row["usd"], row["truncated"], row["provider"], row["invented"], row["numbers"]))
        self.assertIsNone(harness.outcome(PAGE, _reply("x", cost=None), 1)["usd"])

    def test_a_byok_page_costs_the_providers_bill_plus_the_routers_fee(self):
        self.assertEqual(0.0012, harness.billed_usd({"cost": 0.0012}))
        byok = {"cost": 0.0001, "is_byok": True, "cost_details": {"upstream_inference_cost": 0.003}}
        self.assertEqual(0.0031, harness.billed_usd(byok))
        self.assertIsNone(harness.billed_usd({"cost": 0, "is_byok": True, "cost_details": {}}))
        self.assertIsNone(harness.billed_usd({}))

    def test_an_empty_or_malformed_reply_is_an_error_but_a_truncated_one_is_scored(self):
        for bad in ({}, {"choices": []}, _reply(None), _reply("  "), _reply(["x"])):
            self.assertTrue(harness.outcome(PAGE, bad, 1)["error"], bad)
        cut = harness.outcome(PAGE, _reply("TOTAL 41", finish="length"), 1)
        self.assertFalse(cut["error"])
        self.assertTrue(cut["truncated"])


class SummaryTests(unittest.TestCase):
    def _rows(self, errors: int, unbilled: bool = False) -> list[dict]:
        rows = [{"id": f"p{i}", "type": "book" if i % 2 else "receipt", "error": False, "score": 0.5 + (i % 2) * 0.25, "fields": 2,
                 "field_hits": 1, "truncated": i == 0, "usd": None if unbilled and i == 1 else 0.001, "seconds": float(i), "provider": "P",
                 "numbers": 4, "invented": 1 if i < 4 else 0}
                 for i in range(40)]
        return rows + [{"id": f"e{i}", "type": "book", "error": True, "code": "HTTPError", "fields": 0} for i in range(errors)]

    def test_a_row_carries_the_contract_fields(self):
        row = harness.summarize("m/x", self._rows(2), "seed", "P")
        # Two failed book pages score 0 inside read_score: (20 * 0.75 + 20 * 0.5) / 42.
        self.assertEqual((0.5952, {"book": 0.6818, "receipt": 0.5}, {"book": 22, "receipt": 20}, 0.5, 0.025, 0.001, 19.5, 42, 40, 2, 1, False, "P"),
                         (row["read_score"], row["by_type"], row["by_type_n"], row["field_score"], row["hallucination_rate"],
                          row["usd_per_page"], row["p50_latency_s"], row["pages_attempted"], row["pages_scored"], row["errors"],
                          row["truncated"], row["excluded"], row["provider"]))
        lo, hi = row["read_score_ci"]
        self.assertTrue(lo <= row["read_score"] <= hi)
        self.assertNotIn("reference", json.dumps(row))

    def test_more_than_five_percent_failed_pages_excludes_the_row(self):
        self.assertFalse(harness.summarize("m", self._rows(2), "s")["excluded"])  # 2 of 42
        self.assertTrue(harness.summarize("m", self._rows(3), "s")["excluded"])  # 3 of 43

    def test_an_unbilled_page_leaves_the_row_unpriced_never_free(self):
        self.assertIsNone(harness.summarize("m", self._rows(0, unbilled=True), "s")["usd_per_page"])


class CandidateTests(unittest.TestCase):
    NOW = 2_000_000_000.0

    def _model(self, **over) -> dict:
        model = {"id": "v/vision", "created": int(self.NOW) - 86400, "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
                 "pricing": {"prompt": "0.0000001", "completion": "0.0000004"}, "reasoning": {"mandatory": False}}
        model.update(over)
        return model

    def test_only_recent_affordable_vision_models_that_can_skip_reasoning(self):
        self.assertTrue(harness.is_candidate(self._model(), now=self.NOW))
        rejected = [
            self._model(id="v/vision:free"), self._model(id="~v/latest"),
            self._model(architecture={"input_modalities": ["text"], "output_modalities": ["text"]}),
            self._model(pricing={"prompt": "0.000003", "completion": "0.000015"}),
            self._model(pricing={"prompt": "0", "completion": "0"}),
            self._model(reasoning={"mandatory": True}),
            self._model(created=int(self.NOW) - 400 * 86400),
        ]
        for model in rejected:
            self.assertFalse(harness.is_candidate(model, now=self.NOW), model)

    def test_new_and_retry_rows_run_before_stale_ones(self):
        now = datetime(2026, 12, 6, tzinfo=UTC)
        results = {"rows": [
            {"id": "a", "excluded": False, "scored_at": "2026-12-01T00:00:00Z"},
            {"id": "b", "excluded": False, "scored_at": "2026-10-01T00:00:00Z"},
            {"id": "c", "excluded": True, "attempts": 1, "scored_at": "2026-12-01T00:00:00Z"},
            {"id": "d", "excluded": True, "attempts": 3, "scored_at": "2026-12-01T00:00:00Z"},
        ]}
        found = [{"id": i} for i in "abcde"]
        self.assertEqual(["c", "e", "b"], [m["id"] for m in harness.pick(results, found, now=now)])


class PublishedBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = json.loads((BOARD / "results.json").read_text(encoding="utf-8"))
        cls.spec = json.loads((BOARD / "items.json").read_text(encoding="utf-8"))

    def test_the_board_matches_the_harness_identity(self):
        fresh = harness.empty_results()
        for key in ("object", "schema_version", "harness_version", "metric", "metric_direction", "item_set_sha256", "datasets", "scored_at"):
            if key == "scored_at":
                self.assertRegex(self.results[key], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
                continue
            self.assertEqual(fresh[key], self.results[key], key)
        self.assertEqual("evalrank.board", self.results["object"])
        self.assertEqual(1, self.results["schema_version"])

    def test_cord_pages_are_pinned_to_one_revision_and_their_rows(self):
        cord = self.spec["cord"]
        self.assertEqual(("CC-BY-4.0", 40, 64), (cord["license"], len(cord["revision"]), len(cord["parquet_sha256"])))
        self.assertIn(cord["revision"], cord["url"])
        photos = [i for i in self.spec["items"] if i["source"] == "cord"]
        self.assertEqual({"receipt_photo"}, {i["type"] for i in photos})
        self.assertEqual(len(photos), len({i["row"] for i in photos}))
        self.assertTrue(all(len(i["image_sha256"]) == 64 for i in photos))

    def test_every_own_page_matches_its_pinned_digest(self):
        for item in self.spec["items"]:
            if item["source"] == "evalrank":
                self.assertEqual(item["image_sha256"], hashlib.sha256((BOARD / item["image"]).read_bytes()).hexdigest(), item["id"])
                for field in item["fields"]:
                    self.assertIn(harness.normalize(field), harness.normalize(item["reference"]), item["id"])
            else:
                self.assertNotIn("reference", item)  # third-party text is rebuilt at run time, never committed

    def test_every_row_is_consistent_with_its_pages(self):
        types = {i["type"] for i in self.spec["items"]}
        self.assertTrue(self.results["rows"])
        ids = [r["id"] for r in self.results["rows"]]
        self.assertEqual(len(ids), len(set(ids)))
        for row in self.results["rows"]:
            pages = row["page_results"]
            answered = [p for p in pages if not p["error"]]
            self.assertEqual((len(pages), len(answered), len(pages) - len(answered)), (row["pages_attempted"], row["pages_scored"], row["errors"]))
            self.assertEqual(row["errors"] > harness.MAX_ERROR_RATE * row["pages_attempted"], row["excluded"])
            self.assertAlmostEqual(sum(p["score"] for p in answered) / len(pages), row["read_score"], places=3)  # failures score 0
            self.assertEqual(set(row["by_type"]), set(row["by_type_n"]))
            self.assertEqual(row["pages_attempted"], sum(row["by_type_n"].values()))
            self.assertTrue(set(row["by_type"]) <= types)
            lo, hi = row["read_score_ci"]
            self.assertTrue(lo <= row["read_score"] <= hi or row["excluded"])
            self.assertTrue(row["hallucination_rate"] is None or 0 <= row["hallucination_rate"] <= 1)
            self.assertTrue(0 <= row["read_score"] <= 1)
            self.assertTrue(row["usd_per_page"] is None or row["usd_per_page"] > 0)
        ranked = [r for r in self.results["rows"] if not r["excluded"]]
        self.assertEqual(sorted(ranked, key=lambda r: -r["read_score"]), ranked)

    def test_no_reference_text_is_republished(self):
        text = (BOARD / "results.json").read_text(encoding="utf-8")
        for item in self.spec["items"]:
            ref = item.get("reference", "")
            for start in range(0, max(len(ref) - 40, 0), 40):
                self.assertNotIn(ref[start:start + 40], text)


if __name__ == "__main__":
    unittest.main()

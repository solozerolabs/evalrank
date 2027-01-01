"""The quick-decision board harness: items, parsing, scoring, request shape, retries, spend."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "quick-decision"
_SPEC = importlib.util.spec_from_file_location("quick_decision_harness", BOARD / "harness.py")
harness = importlib.util.module_from_spec(_SPEC)
sys.modules["quick_decision_harness"] = harness
_SPEC.loader.exec_module(harness)

NOW = 1_800_000_000
KINDS = {
    "k": {
        "kind": "k",
        "instruction": "Decide.",
        "options": [{"value": v, "meaning": f"means {v}"} for v in ("yes", "no", "unclear")],
        "unsure": "unclear",
    }
}


def _model(**overrides):
    model = {
        "id": "vendor/model",
        "created": NOW - 86400,
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "pricing": {"prompt": "0.0000001", "completion": "0.0000004"},
        "supported_parameters": ["response_format", "structured_outputs", "temperature", "reasoning"],
        "reasoning": {"mandatory": False, "supported_efforts": ["high", "low", "none"]},
    }
    model.update(overrides)
    return model


def _items(per_answer=2):
    return [
        {"id": f"k-{answer}-{n}", "kind": "k", "lang": "en" if n % 2 else "de", "input": f"text {answer} {n}",
         "options": ["yes", "no", "unclear"], "answer": answer, "note": "why"}
        for answer in ("yes", "no", "unclear")
        for n in range(per_answer)
    ]


def _record(answer, error=None, **more):
    return {"answer": answer, "error": error, "seconds": 1.0, "cost": 0.001, **more}


def _reply(content, finish="stop", cost=0.001):
    return 200, {
        "choices": [{"finish_reason": finish, "message": {"content": content}}],
        "usage": {"cost": cost, "prompt_tokens": 10, "completion_tokens": 5},
        "provider": "Host",
    }


def setUpModule():
    """Every model is the newest of its line here; ``test_newest.py`` checks that rule."""
    stand_in = mock.patch.object(harness.newest, "only", side_effect=lambda found, *, key: list(found))
    stand_in.start()
    unittest.addModuleCleanup(stand_in.stop)


class ItemTests(unittest.TestCase):
    def setUp(self):
        self.items = harness.load_items()
        self.kinds = harness.load_kinds()

    def test_the_committed_files_are_the_frozen_set(self):
        harness.check_frozen()
        with mock.patch.object(harness, "ITEM_SET_SHA256", "0" * 64), self.assertRaises(SystemExit):
            harness.check_frozen()

    def test_every_item_is_well_formed_and_unique(self):
        self.assertEqual(373, len(self.items))
        self.assertEqual(len(self.items), len({item["id"] for item in self.items}))
        self.assertEqual(len(self.items), len({item["input"] for item in self.items}))
        for item in self.items:
            with self.subTest(item=item["id"]):
                self.assertEqual({"id", "kind", "lang", "input", "options", "answer", "note"}, set(item))
                self.assertEqual([o["value"] for o in self.kinds[item["kind"]]["options"]], item["options"])
                self.assertIn(item["answer"], item["options"])

    def test_the_set_is_balanced_enough_to_score(self):
        self.assertEqual(set(self.kinds), {item["kind"] for item in self.items})
        for kind, spec in self.kinds.items():
            mine = [item for item in self.items if item["kind"] == kind]
            with self.subTest(kind=kind):
                self.assertTrue(30 <= len(mine) <= 40)
                counts = Counter(item["answer"] for item in mine)
                self.assertEqual({o["value"] for o in spec["options"]}, set(counts))
                if kind == "lasting_rule":  # the README says so: few such items stood up to review
                    self.assertEqual(2, counts.pop("unclear"))
                    counts["unclear"] = 9
                self.assertGreaterEqual(min(counts.values()), 5)
                self.assertLessEqual(max(counts.values()) - min(counts.values()), 5)
                self.assertGreaterEqual(sum(item["lang"] != "en" for item in mine), 12)
                self.assertIn(spec["unsure"], counts)
        self.assertEqual(150, sum(item["lang"] != "en" for item in self.items))
        self.assertEqual(16, len({item["lang"] for item in self.items} - {"en"}))

    def test_the_text_is_invented_and_plain(self):
        for item in self.items:
            text = json.dumps(item, ensure_ascii=False)
            with self.subTest(item=item["id"]):
                self.assertNotRegex(text, "[\u2013\u2014]")
                for domain in re.findall(r"(?:@|https?://|www\.)([\w.-]+)", text):
                    self.assertTrue(domain.rstrip(".").endswith((".example", ".test")), domain)

    def test_no_item_names_a_private_system(self):
        # The boundary check does not read .jsonl, so its own patterns run here.
        spec = importlib.util.spec_from_file_location("boundary", ROOT / "scripts" / "check_public_boundary.py")
        boundary = importlib.util.module_from_spec(spec)
        sys.modules["boundary"] = boundary
        spec.loader.exec_module(boundary)
        text = (BOARD / "items.jsonl").read_text(encoding="utf-8")
        for pattern in (*boundary.SECRET_VALUE_PATTERNS, *(p for p, _ in boundary.PRIVATE_INTERNAL_TERM_PATTERNS)):
            self.assertIsNone(pattern.search(text), pattern.pattern)

    def test_the_outside_labels_match_the_set(self):
        labels = json.loads((BOARD / "outside_labels.json").read_text(encoding="utf-8"))
        by_id = {item["id"]: item for item in self.items}
        self.assertEqual(17, len(labels["removed_after_full_run"]))
        self.assertLessEqual(set(labels["kept_with_a_note"]), set(by_id))
        for removed in (*labels["removed"], *labels["removed_after_pilot"], *labels["removed_after_full_run"]):
            self.assertNotIn(removed["id"], by_id)
            self.assertTrue(removed["reason"])
        self.assertTrue(all(removed["key"] not in removed["readers"] for removed in labels["removed"]))


class ParseTests(unittest.TestCase):
    def test_only_the_asked_shape_is_an_answer(self):
        for content, expected in (
            ('{"answer": "yes"}', ("yes", None)),
            (' {"answer":"no"}\n', ("no", None)),
            ('```json\n{"answer": "yes"}\n```', (None, "wrong_shape")),
            ("yes", (None, "wrong_shape")),
            ('"yes"', (None, "wrong_shape")),
            ('{"answer": ["yes"]}', (None, "wrong_shape")),
            ('{"answer": "yes", "why": "x"}', (None, "wrong_shape")),
            ('{"answer": "Yes"}', (None, "not_an_option")),
            ('{"answer": "maybe"}', (None, "not_an_option")),
            ("  ", (None, "empty")),
            (None, (None, "empty")),
        ):
            with self.subTest(content=content):
                self.assertEqual(expected, harness.parse_answer(content, ["yes", "no"]))

    def test_a_cut_off_or_refused_reply_is_shown_as_that(self):
        def read(content, finish, **message):
            reply = {"choices": [{"finish_reason": finish, "message": {"content": content, **message}}]}
            return harness.read_chat(reply, ["yes"])[:2]

        self.assertEqual((None, "cut_off"), read('{"answer": "y', "length"))
        self.assertEqual((None, "cut_off"), read("", "length"))
        self.assertEqual(("yes", None), read('{"answer": "yes"}', "length"))
        self.assertEqual((None, "refused"), read(None, "content_filter"))
        self.assertEqual((None, "refused"), read(None, "stop", refusal="No."))

    def test_a_decision_reply_is_read_by_its_type(self):
        def read(answer):
            return harness.read_decision({"answers": {"answer": answer} if answer else {}}, ["yes"])[:2]

        self.assertEqual(("yes", None), read({"type": "choice", "choice": "yes"}))
        self.assertEqual((None, "not_an_option"), read({"type": "choice", "choice": "other"}))
        self.assertEqual((None, "refused"), read({"type": "refusal"}))
        self.assertEqual((None, "wrong_shape"), read({"type": "noul", "noul": 0.4}))
        self.assertEqual((None, "empty"), read(None))

    def test_no_price_is_never_free(self):
        self.assertEqual(0.002, harness.usage_facts({"cost": 0.002})["cost"])
        self.assertIsNone(harness.usage_facts({"cost": 0})["cost"])
        self.assertIsNone(harness.usage_facts(None)["cost"])
        # A key the host bills directly: the host's charge counts, and its absence is no price.
        byok = {"cost": 0.0001, "is_byok": True}
        self.assertAlmostEqual(
            0.0031, harness.usage_facts({**byok, "cost_details": {"upstream_inference_cost": 0.003}})["cost"]
        )
        self.assertIsNone(harness.usage_facts(byok)["cost"])


class ScoreTests(unittest.TestCase):
    def _facts(self, answer_for, items=None, lost=0.0):
        items = items or _items()
        return harness.facts(items, KINDS, {i["id"]: answer_for(i) for i in items if answer_for(i)}, lost)

    def test_perfect_is_one_and_one_fixed_answer_is_one_over_the_options(self):
        self.assertEqual(1.0, self._facts(lambda i: _record(i["answer"]))["balanced_accuracy"])
        self.assertAlmostEqual(1 / 3, self._facts(lambda i: _record("yes"))["balanced_accuracy"], places=5)

    def test_options_weigh_equally_whatever_their_size(self):
        items = [i for i in _items(10) if i["answer"] != "no" or i["id"] == "k-no-0"]
        facts = self._facts(lambda i: _record("yes" if i["answer"] == "no" else i["answer"]), items)
        self.assertAlmostEqual(2 / 3, facts["balanced_accuracy"], places=5)

    def test_kinds_weigh_equally_whatever_their_size(self):
        items = _items(1) + [{**i, "id": "m" + i["id"], "kind": "m"} for i in _items(5)]
        answers = {i["id"]: i["answer"] if i["kind"] == "k" else None for i in items}
        self.assertEqual(0.5, harness.balanced(items, answers)[0])

    def test_an_error_is_a_wrong_answer_and_is_shown(self):
        facts = self._facts(
            lambda i: _record(None, "wrong_shape") if i["id"] == "k-yes-0" else _record(i["answer"])
        )
        self.assertAlmostEqual((0.5 + 1 + 1) / 3, facts["balanced_accuracy"], places=5)
        self.assertEqual({"wrong_shape": 1}, facts["errors_by_type"])
        self.assertEqual(1, facts["kinds"]["k"]["errors"])

    def test_a_missing_answer_never_shrinks_the_total(self):
        facts = self._facts(lambda i: None if i["id"] == "k-yes-0" else _record(i["answer"]))
        self.assertEqual(6, facts["n"])
        self.assertLess(facts["balanced_accuracy"], 1)
        self.assertEqual({"no_reply": 1}, facts["errors_by_type"])

    def test_sure_and_unsure_are_both_measured(self):
        always_open = self._facts(lambda i: _record("unclear"))
        self.assertEqual((0.0, 1.0), (always_open["wrongly_sure_rate"], always_open["wrongly_unsure_rate"]))
        never_open = self._facts(lambda i: _record("yes"))
        self.assertEqual((1.0, 0.0), (never_open["wrongly_sure_rate"], never_open["wrongly_unsure_rate"]))
        broken = self._facts(lambda i: _record(None, "empty"))
        self.assertEqual((0.0, 0.0), (broken["wrongly_sure_rate"], broken["wrongly_unsure_rate"]))

    def test_the_range_holds_the_score_and_narrows_with_more_items(self):
        def width(per_answer):
            low, high = self._facts(lambda i: _record(i["answer"]), _items(per_answer))["range_95"]
            self.assertTrue(low < 1.0 <= high)
            return high - low

        self.assertGreater(width(2), width(40))

    def test_one_bad_host_shows_as_that_host(self):
        def answer(item):
            if item["id"] == "k-yes-0":
                return _record(None, "wrong_shape", host="Bad")
            if item["id"] == "k-no-0":
                return _record(None, "timeout")
            return None if item["id"] == "k-no-1" else _record(item["answer"], host="Good")

        facts = self._facts(answer)
        expected = {"Bad": {"errors": 1, "items": 1}, "unknown": {"errors": 2, "items": 2}}
        self.assertEqual(expected, facts["errors_by_host"])
        self.assertEqual(facts["errors"], sum(host["errors"] for host in facts["errors_by_host"].values()))

    def test_cost_counts_billed_failures_and_is_null_when_a_price_is_missing(self):
        priced = self._facts(lambda i: _record(i["answer"]), lost=0.006)
        self.assertAlmostEqual(2.0, priced["cost_per_1000_usd"])
        unpriced = self._facts(lambda i: _record(i["answer"], cost=None if i["id"] == "k-yes-0" else 0.001))
        self.assertIsNone(unpriced["cost_per_1000_usd"])


class RequestTests(unittest.TestCase):
    def test_the_least_thinking_a_model_allows(self):
        for reasoning, expected in (
            ({"mandatory": False, "supported_efforts": ["high", "none"]}, "off"),
            ({"mandatory": False}, "off"),
            ({"mandatory": True, "supported_efforts": ["high", "low", "minimal"]}, "minimal"),
            ({"mandatory": True, "supported_efforts": ["max", "high"]}, "high"),
            ({"mandatory": True, "supported_efforts": None}, "minimal"),
            ({"mandatory": True}, "on"),
        ):
            with self.subTest(reasoning=reasoning):
                self.assertEqual(expected, harness.lowest_effort(_model(reasoning=reasoning)))
        self.assertIsNone(harness.lowest_effort(_model(reasoning=None, supported_parameters=["response_format"])))

    def test_the_request_says_its_setting_outright_and_never_sends_the_key(self):
        item = _items()[0]
        body = harness.chat_body("m", item, KINDS["k"], harness.first_shape(_model(), "off"))
        self.assertEqual({"enabled": False}, body["reasoning"])
        self.assertEqual(0, body["temperature"])
        schema = body["response_format"]["json_schema"]["schema"]
        self.assertEqual(item["options"], schema["properties"]["answer"]["enum"])
        self.assertEqual(item["input"], body["messages"][1]["content"])
        sent = json.dumps(body)
        self.assertNotIn(item["note"], sent)
        self.assertNotIn(item["id"], sent)
        low = harness.chat_body("m", item, KINDS["k"], {"effort": "low", "output": "json", "temperature": False})
        self.assertEqual("low", low["reasoning"]["effort"])
        self.assertNotIn("temperature", low)
        self.assertEqual({"type": "json_object"}, low["response_format"])
        bare = harness.chat_body("m", item, KINDS["k"], {"effort": None, "output": "json", "temperature": False})
        self.assertNotIn("reasoning", bare)

    def test_a_refused_request_asks_for_one_thing_less(self):
        shape = {"effort": "off", "output": "schema", "temperature": True}
        self.assertEqual("low", harness.next_shape(shape, 400, _model())["effort"])
        self.assertEqual({**shape, "temperature": False}, harness.next_shape(shape, 404, _model()))
        last = {"effort": "low", "output": "json", "temperature": False}
        self.assertEqual(last, harness.next_shape({**last, "output": "schema"}, 400, _model()))
        self.assertIsNone(harness.next_shape(last, 404, _model()))


class CandidateTests(unittest.TestCase):
    def test_the_rule(self):
        self.assertTrue(harness.is_candidate(_model(), now=NOW))
        for model in (
            _model(id="vendor/model:free"),
            _model(id="vendor/model:batch"),
            _model(id="~vendor/model-latest"),
            _model(id="openrouter/auto"),
            _model(pricing={"prompt": "0.000003", "completion": "0.000004"}),
            _model(pricing={"prompt": "0.000001", "completion": "0.000011"}),
            _model(pricing={"prompt": "0", "completion": "0"}),
            _model(supported_parameters=["temperature"]),
            _model(created=NOW - 400 * 86400),
            _model(architecture={"input_modalities": ["text"], "output_modalities": ["decisions"]}),
        ):
            with self.subTest(model=model):
                self.assertFalse(harness.is_candidate(model, now=NOW))

    def test_a_decision_model_is_never_a_candidate_and_needs_a_price(self):
        model = _model(
            architecture={"input_modalities": ["text"], "output_modalities": ["decisions"]},
            endpoints=["/api/v1/decisions"], pricing={"prompt": "0.0000001", "completion": "0"},
        )
        self.assertTrue(harness.is_decision_model(model, now=NOW))
        self.assertFalse(harness.is_candidate(model, now=NOW))
        self.assertFalse(harness.is_decision_model({**model, "id": "vendor/model:free"}, now=NOW))
        self.assertFalse(harness.is_decision_model({**model, "pricing": {"prompt": "0", "completion": "0"}}, now=NOW))


class RunTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.trace = Path(self.dir.name) / "trace.jsonl"
        sleep = mock.patch.object(harness.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def _score(self, post, *, model=None, limit=10.0, decisions=False):
        self.budget = harness.Budget(limit)
        asker = harness.Asker(model or _model(), "key", harness.Trace(self.trace), self.budget, decisions=decisions)
        with mock.patch.object(harness, "post", side_effect=post) as posted:
            try:
                effort = None if decisions else harness.lowest_effort(asker.model)
                return harness.score_model(asker, _items(), KINDS, effort=effort, concurrency=2)
            finally:
                self.calls = posted.call_count

    def _main(self, argv, post, *, models=None, limit="1"):
        """``main`` with a small item set, a made-up catalog and a made-up host: ``(exit code, results)``."""
        path = Path(self.dir.name) / "results.json"
        models = models or [_model(created=int(harness.time.time()))]
        command, *rest = argv
        with (
            mock.patch.object(harness, "_catalog", return_value=models),
            mock.patch.object(harness, "post", side_effect=post) as posted,
            mock.patch.object(harness, "load_items", return_value=_items()),
            mock.patch.object(harness, "load_kinds", return_value=KINDS),
            mock.patch.dict(harness.os.environ, {"OPENROUTER_API_KEY": "key"}),
            mock.patch.object(harness.sys, "stderr"),
        ):
            code = harness.main(
                [command, "--results", str(path), "--trace", str(self.trace), "--max-usd", limit, *rest]
            )
        self.asked = {call.args[1]["model"] for call in posted.call_args_list}
        return code, json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    @staticmethod
    def _right(_path, body, _key):
        return _reply(json.dumps({"answer": body["messages"][1]["content"].split()[1]}))

    def test_a_second_run_asks_and_pays_nothing(self):
        first = self._score(self._right)
        self.assertEqual((1.0, "scored", 6), (first["balanced_accuracy"], first["status"], self.calls))
        self.assertAlmostEqual(0.006, self.budget.spent)
        second = self._score(self._right)
        self.assertEqual((0, 0.0), (self.calls, self.budget.spent))
        self.assertEqual(first["cost_per_1000_usd"], second["cost_per_1000_usd"])

    def test_a_trace_cut_off_mid_line_still_loads(self):
        self._score(self._right)
        with self.trace.open("a") as handle:
            handle.write('{"key": "abc", "fin')
        self._score(self._right)
        self.assertEqual(0, self.calls)

    def test_a_busy_host_that_clears_is_not_an_error(self):
        seen = Counter()

        def busy_once(path, body, key):
            seen[body["messages"][1]["content"]] += 1
            return (429, {"error": {"code": 429}}) if seen[body["messages"][1]["content"]] == 1 else self._right(path, body, key)

        row = self._score(busy_once)
        self.assertEqual(("scored", 0, 1.0), (row["status"], row["errors"], row["balanced_accuracy"]))

    def test_too_many_unanswered_items_leave_the_row_unfinished(self):
        def one_dead(path, body, key):
            if body["messages"][1]["content"] == "text no 1":
                return 503, {}
            return self._right(path, body, key)

        row = self._score(one_dead)
        self.assertEqual(("unfinished", None), (row["status"], row["balanced_accuracy"]))

    def test_a_timeout_is_the_models_error_at_sixty_seconds_and_is_not_retried(self):
        def slow(path, body, key):
            if body["messages"][1]["content"] == "text no 1":
                raise TimeoutError
            return self._right(path, body, key)

        row = self._score(slow)
        self.assertEqual(6, self.calls)
        self.assertEqual({"timeout": 1}, row["errors_by_type"])
        self.assertEqual(60, row["seconds_p90"])
        self.assertAlmostEqual(1.0, row["cost_per_1000_usd"])

    def test_unavailable_has_no_score_and_no_zeros(self):
        row = self._score(lambda *_: (404, {"error": {"code": 404}}))
        self.assertEqual("unavailable", row["status"])
        self.assertTrue(all(row[key] is None for key in harness.FACT_KEYS))

    def test_a_model_that_must_think_moves_to_its_lowest_effort(self):
        def must_think(path, body, key):
            return self._right(path, body, key) if "effort" in body["reasoning"] else (400, {"error": {"code": 400}})

        row = self._score(must_think)
        self.assertEqual(("scored", "reasoning_low"), (row["status"], row["mode"]))

    def test_a_filter_is_a_refusal_but_a_refused_key_stops_the_run(self):
        flagged = (403, {"error": {"code": 403, "metadata": {"reasons": ["x"]}}})
        self.assertEqual({"refused": 6}, self._score(lambda *_: flagged)["errors_by_type"])
        self.trace.unlink()
        for status in (401, 402, 403):
            with self.subTest(status=status), self.assertRaises(harness.KeyRefused):
                self._score(lambda *_, status=status: (status, {"error": {"code": status}}))

    def test_a_refused_key_ends_with_another_code_than_the_spend_limit(self):
        for status in (401, 402, 403):
            with self.subTest(status=status):
                code, _results = self._main(["run"], lambda *_, s=status: (s, {"error": {"code": s}}))
                self.assertEqual(4, code)
        code, results = self._main(["run"], self._right, limit="0.0035")
        self.assertEqual((3, []), (code, results["models"] if results else []))

    def test_the_spend_limit_stops_before_it_is_passed_and_keeps_the_answers(self):
        with self.assertRaises(harness.Stop) as stopped:
            self._score(self._right, limit=0.0035)
        self.assertNotIsInstance(stopped.exception, harness.KeyRefused)
        self.assertLessEqual(self.budget.spent, 0.0035)
        kept = self.calls
        self.assertTrue(0 < kept < 6)
        self._score(self._right)
        self.assertEqual(6 - kept, self.calls)

    def test_a_decision_model_goes_to_its_own_endpoint(self):
        def decide(path, body, _key):
            self.assertEqual("/decisions", path)
            self.assertEqual({"yes", "no", "unclear"}, set(body["questions"]["answer"]["criteria"]))
            choice = body["state"].split()[1]
            return 200, {"answers": {"answer": {"type": "choice", "choice": choice}}, "usage": {"cost": 0.0001}}

        row = self._score(decide, decisions=True)
        self.assertEqual((1.0, "decisions"), (row["balanced_accuracy"], row["mode"]))

    def test_without_a_limit_nothing_is_asked(self):
        with (
            mock.patch.object(harness, "_catalog", return_value=[_model(created=int(harness.time.time()))]),
            mock.patch.object(harness, "post") as posted,
            mock.patch.object(harness.sys, "stderr"),
        ):
            results = Path(self.dir.name) / "results.json"
            self.assertEqual(0, harness.main(["run", "--results", str(results)]))
            posted.assert_not_called()
            self.assertFalse(results.exists())

    def test_only_rows_without_a_score_are_asked_again(self):
        now = int(harness.time.time())
        models = [_model(id=f"vendor/{name}", created=now) for name in ("busy", "gone", "good")]

        def first(path, body, key):
            if body["model"] == "vendor/gone":
                return 404, {"error": {"code": 404}}
            if body["model"] == "vendor/busy" and body["messages"][1]["content"] == "text no 1":
                return 503, {}
            return self._right(path, body, key)

        code, results = self._main(["run"], first, models=models)
        status = {row["model"]: row["status"] for row in results["models"]}
        self.assertEqual(0, code)
        self.assertEqual({"vendor/busy": "unfinished", "vendor/gone": "unavailable", "vendor/good": "scored"}, status)
        kept = next(row for row in results["models"] if row["model"] == "vendor/good")

        self.trace.unlink()  # a weekly runner starts without the old answers
        code, results = self._main(["run"], self._right, models=models)
        self.assertEqual({"vendor/busy", "vendor/gone"}, self.asked)
        self.assertEqual({"scored"}, {row["status"] for row in results["models"]})
        self.assertIn(kept, results["models"])

    def test_a_medium_run_is_a_fact_beside_the_score_and_never_the_score(self):
        reasoning = {"mandatory": False, "supported_efforts": ["low", "medium", "none"]}
        models = [_model(created=int(harness.time.time()), reasoning=reasoning)]
        _code, results = self._main(["run"], self._right, models=models)
        [before] = results["models"]

        def always_yes(*_):
            return _reply('{"answer": "yes"}')

        _code, results = self._main(["medium"], always_yes, models=models)
        [after] = results["models"]
        self.assertEqual({**before, "medium": None}, {**after, "medium": None})
        self.assertEqual((1.0, "reasoning_off"), (after["balanced_accuracy"], after["mode"]))
        self.assertEqual("reasoning_medium", after["medium"]["mode"])
        self.assertAlmostEqual(1 / 3, after["medium"]["balanced_accuracy"], places=5)
        self._main(["medium"], always_yes, models=models)
        self.assertEqual(set(), self.asked)  # it is not bought twice

    def test_rows_from_another_item_set_or_prompt_are_never_kept(self):
        path = Path(self.dir.name) / "results.json"
        items = _items()
        board = {**harness.empty_results(items), "models": [{"model": "vendor/model", "status": "scored"}]}
        path.write_text(json.dumps(board), encoding="utf-8")
        self.assertEqual(board, harness.load_results(path, items))
        for key in harness.IDENTITY:
            with self.subTest(key=key):
                path.write_text(json.dumps({**board, key: "other"}), encoding="utf-8")
                self.assertEqual([], harness.load_results(path, items)["models"])

    def test_the_ten_best_are_by_score_and_leave_out_rows_without_one(self):
        rows = [
            {"model": f"vendor/{n}", "status": "scored", "balanced_accuracy": score}
            for n, score in enumerate((0.5, 0.9, 0.7))
        ]
        rows.append({"model": "vendor/none", "status": "unavailable", "balanced_accuracy": None})
        self.assertEqual(["vendor/1", "vendor/2"], harness.best({"models": rows}, 2))


class ResultsTests(unittest.TestCase):
    def test_the_committed_board_matches_the_frozen_set(self):
        results = json.loads((BOARD / "results.json").read_text(encoding="utf-8"))
        fresh = harness.empty_results(harness.load_items())
        for key in ("object", "schema_version", "metric", "metric_direction", "items", *harness.IDENTITY):
            self.assertEqual(fresh[key], results[key], key)
        for field in ("models", "decision_models"):
            names = [row["model"] for row in results[field]]
            self.assertEqual(sorted(set(names)), names)
            for row in results[field]:
                with self.subTest(model=row["model"]):
                    self.assertTrue(set(harness.FACT_KEYS) <= set(row))
                    if row["status"] != "scored":
                        self.assertIsNone(row["balanced_accuracy"])
                        continue
                    self.assertEqual(results["items"], row["n"])
                    low, high = row["range_95"]
                    self.assertTrue(0 <= low <= row["balanced_accuracy"] <= high <= 1)
                    mean = sum(kind["balanced_accuracy"] for kind in row["kinds"].values()) / len(row["kinds"])
                    self.assertAlmostEqual(mean, row["balanced_accuracy"], places=5)
                    self.assertEqual(row["errors"], sum(row["errors_by_type"].values()))
                    self.assertEqual(row["errors"], sum(host["errors"] for host in row["errors_by_host"].values()))
                    self.assertNotEqual(0, row["cost_per_1000_usd"])
        self.assertTrue(all(row["servable"] is False for row in results["decision_models"]))


if __name__ == "__main__":
    unittest.main()

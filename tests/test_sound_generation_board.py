"""The sound-generation board harness: the pool rule, request shaping, stage A, the panel, scoring."""

from __future__ import annotations

import array
import hashlib
import importlib.util
import json
import math
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "sound-generation"
_SPEC = importlib.util.spec_from_file_location("sound_generation_harness", BOARD / "harness.py")
harness = importlib.util.module_from_spec(_SPEC)
sys.modules["sound_generation_harness"] = harness
_SPEC.loader.exec_module(harness)

#: Shapes fal's sound-effect schemas take (ElevenLabs: duration_seconds 0.5-22 + output_format
#: enum; Stable Audio 3: seconds_total integer 1-47 in an anyOf).
ELEVEN = {"text": {"type": "string"}, "duration_seconds": {"anyOf": [{"type": "number", "minimum": 0.5, "maximum": 22}, {"type": "null"}]},
          "output_format": {"enum": ["mp3_44100_128", "pcm_44100"]}, "loop": {"type": "boolean"}}
STABLE = {"prompt": {"type": "string"}, "seconds_total": {"type": "integer", "minimum": 1, "maximum": 47}, "num_samples": {"type": "integer"}}


def tone(seconds: float, *, level: float = 0.3, rate: int = 48_000, lead: float = 0.0) -> array.array:
    out = array.array("h", [0] * int(lead * rate))
    out.extend(int(32767 * level * math.sin(2 * math.pi * 440 * i / rate)) for i in range(int(seconds * rate)))
    return out


class PoolTests(unittest.TestCase):
    def test_requests_are_what_a_product_sends(self):
        self.assertEqual({"text": "a click", "duration_seconds": 0.5, "loop": False, "output_format": "pcm_44100"}, harness.sound_inputs(ELEVEN, "a click", 0.5))
        # Whole seconds round UP: a mixer trims a long take, a short one cannot be grown.
        self.assertEqual({"prompt": "rain", "seconds_total": 3, "num_samples": 1}, harness.sound_inputs(STABLE, "rain", 2.2))
        self.assertEqual(1, harness.sound_inputs(STABLE, "a click", 0.4)["seconds_total"])

    def test_no_text_or_length_input_is_refused(self):
        with self.assertRaises(harness.Refused):
            harness.sound_inputs({"duration": {"type": "number"}}, "x", 1)
        with self.assertRaises(harness.Refused):
            harness.sound_inputs({"prompt": {"type": "string"}}, "x", 1)

    def test_the_pool_is_commercial_sound_effects_that_reach_1_to_10_s(self):
        self.assertTrue(harness.in_pool({"endpoint": "elevenlabs/sound-effects/v3", "license": "commercial"}, ELEVEN))
        self.assertFalse(harness.in_pool({"endpoint": "elevenlabs/sound-effects/v3", "license": "research"}, ELEVEN))
        for music in ("fal-ai/lyria2", "fal-ai/minimax-music/v2", "fal-ai/elevenlabs/tts/v3", "fal-ai/stable-audio"):
            self.assertFalse(harness.in_pool({"endpoint": music, "license": "commercial"}, STABLE), music)
        short = {**STABLE, "seconds_total": {"type": "integer", "minimum": 1, "maximum": 5}}
        self.assertFalse(harness.in_pool({"endpoint": "x/sfx", "license": "commercial"}, short))

    def test_audio_url_reads_every_output_shape(self):
        for result in ({"audio_file": {"url": "u"}}, {"audio": {"url": "u"}}, {"audios": [{"url": "u"}]}):
            self.assertEqual("u", harness.audio_url(result))


class StageATests(unittest.TestCase):
    def test_measure_finds_the_audible_span_after_silence(self):
        m = harness.measure(tone(1.0, lead=0.5))
        self.assertAlmostEqual(1.5, m["seconds"], places=2)
        self.assertAlmostEqual(1.0, m["audible_seconds"], delta=0.02)
        self.assertAlmostEqual(0.5, m["lead_seconds"], delta=0.02)
        self.assertTrue(harness.audible(m))

    def test_silence_and_clipping_fail(self):
        self.assertFalse(harness.audible(harness.measure(array.array("h", [0] * 48_000))))
        self.assertFalse(harness.audible(harness.measure(tone(1.0, level=1.2 / 1.2))))  # full scale: clipped

    def test_length_rule(self):
        span = lambda s: {"audible_seconds": s}  # noqa: E731
        self.assertTrue(harness.length_ok(span(10.0), 8.0))
        self.assertFalse(harness.length_ok(span(10.5), 8.0))
        self.assertFalse(harness.length_ok(span(5.9), 8.0))
        # A one-shot passes anything up to max(1.25 x, target + 0.25 s): a 0.3 s click for 0.5 s is fine.
        self.assertTrue(harness.length_ok(span(0.3), 0.5))
        self.assertTrue(harness.length_ok(span(0.75), 0.5))
        self.assertFalse(harness.length_ok(span(0.8), 0.5))
        self.assertFalse(harness.length_ok(span(0.0), 0.5))


class PanelTests(unittest.TestCase):
    def test_two_of_three(self):
        self.assertTrue(harness.panel([True, True, False]))
        self.assertTrue(harness.panel([True, True, None]))
        self.assertFalse(harness.panel([False, False, True]))
        self.assertIsNone(harness.panel([True, False, None]))
        self.assertIsNone(harness.panel([True, None, None]))

    def test_choices_are_fixed_and_hold_the_target_once(self):
        item = harness.items()["prompts"][0]
        options, target = harness.choices(item)
        self.assertEqual((options, target), harness.choices(item))
        self.assertEqual(4, len(set(options)))
        self.assertEqual(item["prompt"], options[target])

    def test_a_decoy_leaves_the_target_out_and_draws_the_other_kind(self):
        prompts = {p["prompt"]: p for p in harness.items()["prompts"]}
        for item in harness.items()["prompts"]:
            options, target = harness.choices(item, with_target=False)
            self.assertIsNone(target)
            self.assertNotIn(item["prompt"], options)
            self.assertTrue(all(harness.one_shot(prompts[o]) != harness.one_shot(item) for o in options))


class RowTests(unittest.TestCase):
    def sound(self, passed: bool, *, error: bool = False, category: str = "ui") -> dict:
        return {"item_id": "x", "category": category, "passed": passed, "error": error, "delivered": True,
                "audible": True, "length": True, "match": passed, "quality": True, "seconds_to_audio": 2.0}

    def test_score_is_the_pass_rate_over_judged_sounds(self):
        row = harness.summarize({"name": "M", "endpoint": "a/b"}, [self.sound(True), self.sound(False), self.sound(True, error=True)], None)
        self.assertEqual(0.5, row["score"])
        self.assertEqual((1, 1, False), (row["passed"], row["errors"], row["excluded"]))
        self.assertEqual({"ui": 0.5}, row["categories"])
        self.assertEqual(set(harness.CHECKS), set(row["check_passes"]))

    def test_more_than_two_errors_excludes_the_row(self):
        sounds = [self.sound(True)] + [self.sound(False, error=True)] * 3
        self.assertTrue(harness.summarize({"name": "M", "endpoint": "a/b"}, sounds, None)["excluded"])

    def test_an_unanswered_panel_is_an_error_not_a_fail(self):
        out = harness.judged({"item_id": "x"}, {"delivered": True, "audible": True, "length": True, "match": None, "quality": True})
        self.assertTrue(out["error"])
        self.assertFalse(out["passed"])

    def test_budget_takes_the_cheapest_first(self):
        prices = {"a": {"unit": "seconds", "unit_price": 0.01}, "b": {"unit": "audios", "unit_price": 0.5}, "c": None}
        chosen, left = harness.within_budget([{"endpoint": e} for e in prices], 4.0, prices.get)
        self.assertEqual(["a", "c"], [c["endpoint"] for c in chosen])
        self.assertEqual(["b"], [c["endpoint"] for c in left])

    def test_pick_skips_scored_rows_and_retries_excluded_ones(self):
        results = {"models": [{"endpoint": "a", "excluded": False}, {"endpoint": "b", "excluded": True, "attempts": 1}, {"endpoint": "c", "excluded": True, "attempts": 3}]}
        found = [{"endpoint": e} for e in "abcd"]
        self.assertEqual(["b", "d"], [c["endpoint"] for c in harness.pick(results, found, set(), rescore=False)])


class BillTests(unittest.TestCase):
    def test_each_sound_is_one_fal_task_at_the_length_it_asked_for(self):
        item = harness.items()["prompts"][0]

        def run(*_a, task=None, **_k):
            task.update(task_id="req-3", wall_s=4.0)
            raise TimeoutError

        with patch.object(harness.clip, "fal_run", side_effect=run):
            sound = harness.score_sound("v/s", STABLE, item, fal_key="k", api_key="k", keep=None)
        self.assertTrue(sound["error"])
        asked = harness.sound_inputs(STABLE, item["prompt"], item["seconds"])["seconds_total"]
        self.assertEqual({"task_id": "req-3", "usd": None, "seconds": float(asked), "wall_s": 4.0, "ok": False}, sound["task"])
        self.assertEqual("fal", harness.summarize({"name": "S", "endpoint": "v/s"}, [sound], None)["host"])

    def test_a_row_no_host_accepted_has_no_billing(self):
        refused = {"item_id": "i", "category": "c", "delivered": False, "passed": False, "code": "no_text_input", "error": False, "task": harness.clip.new_task(None)}
        with patch.object(harness, "model_inputs", return_value={}), patch.object(harness, "score_sound", return_value=refused), patch.object(harness.clip, "list_price", return_value=None):
            row = harness.score_model({"endpoint": "v/s", "name": "S"}, fal_key="k", api_key="k", concurrency=1, keep=None)
        self.assertNotIn("billing", row)


class ItemsTests(unittest.TestCase):
    def test_forty_prompts_eight_per_category_own_licence(self):
        spec = harness.items()
        self.assertEqual("CC0-1.0", spec["license"])
        self.assertEqual(40, len(spec["prompts"]))
        self.assertEqual(40, len({p["id"] for p in spec["prompts"]}))
        cats = [p["category"] for p in spec["prompts"]]
        self.assertEqual({c: 8 for c in ("ui", "transition", "impact", "foley", "ambience")}, {c: cats.count(c) for c in set(cats)})
        self.assertTrue(all(5 <= p["seconds"] <= 10 for p in spec["prompts"] if p["category"] == "ambience"))

    def test_published_results_match_this_harness(self):
        results = json.loads((BOARD / "results.json").read_text(encoding="utf-8"))
        fresh = harness.empty_results()
        for key in harness.IDENTITY:
            self.assertEqual(fresh[key], results[key], key)
        self.assertEqual(hashlib.sha256((BOARD / "items.json").read_bytes()).hexdigest(), results["datasets"][0]["sha256"])
        self.assertLessEqual(results["decoys"]["false_yes"], harness.MAX_DECOY_YES * results["decoys"]["judged"])
        for row in results["models"]:
            judged = row["sounds"] - row["errors"]
            self.assertAlmostEqual(row["passed"] / judged if judged else 0.0, row["score"], places=4)


if __name__ == "__main__":
    unittest.main()

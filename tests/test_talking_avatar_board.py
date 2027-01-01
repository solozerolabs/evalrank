"""The talking-avatar board harness: discovery, input shaping, frame labels, panel, scoring, items."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
from unittest.mock import patch
import unittest
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "talking-avatar"
_SPEC = importlib.util.spec_from_file_location("talking_avatar_harness", BOARD / "harness.py")
harness = importlib.util.module_from_spec(_SPEC)
sys.modules["talking_avatar_harness"] = harness
_SPEC.loader.exec_module(harness)

IMG, AUD = "https://fal.media/still.png", "https://fal.media/line.mp3"


def setUpModule():
    """Every model is the newest of its line here; ``test_newest.py`` checks that rule."""
    stand_in = patch.object(harness.newest, "only", side_effect=lambda found, *, key: list(found))
    stand_in.start()
    unittest.addModuleCleanup(stand_in.stop)


class DiscoveryTests(unittest.TestCase):
    def test_failed_rescore_keeps_prior_measurement_and_saves_success_on_both_sets(self):
        def score(candidate, *args, **kwargs):
            if candidate["endpoint"] == "old":
                raise TimeoutError()
            return {"endpoint": "new", "excluded": False, "score": 1}

        for items in ("items.json", "items-photoreal.json"):
            with (
                self.subTest(items=items),
                tempfile.TemporaryDirectory() as directory,
                patch.object(harness, "ITEMS", BOARD / items),
                patch.dict(harness.os.environ, FAL_API_KEY="test:key", OPENROUTER_API_KEY="test"),
                patch.object(harness, "candidates", return_value=[{"endpoint": "old"}, {"endpoint": "new"}]),
                patch.object(harness, "upload_items", return_value={}),
                patch.object(harness, "score_model", side_effect=score),
            ):
                path = Path(directory) / "results.json"
                prior = {"endpoint": "old", "excluded": False, "score": 0.8}
                original = {**harness.empty_results(), "models": [prior]}
                path.write_text(json.dumps(original))
                self.assertEqual(1, harness.main(["run", "--results", str(path), "--rescore"]))
                rows = {r["endpoint"]: r for r in harness.load_results(path)["models"]}
                self.assertEqual(prior, rows["old"])
                self.assertEqual(1, rows["new"]["score"])

    def test_a_still_and_one_audio_file_make_a_candidate(self):
        self.assertTrue(harness.takes_still_and_audio({"image_url": {"type": "string"}, "audio_url": {}}))
        self.assertTrue(harness.takes_still_and_audio({"image_url": {}, "target_audio_url": {"type": "string"}}))

    def test_reference_lists_or_a_missing_input_are_not_candidates(self):
        self.assertFalse(harness.takes_still_and_audio({"image_url": {}, "audio_url": {"type": "array"}}))
        self.assertFalse(harness.takes_still_and_audio({"image_urls": {}, "audio_url": {}}))
        self.assertFalse(harness.takes_still_and_audio({"image_url": {}, "generate_audio": {"type": "boolean"}}))
        self.assertFalse(harness.takes_still_and_audio({"image_url": {}, "target_audio_url": {}, "reference_image_urls": {"type": "array"}}))

    def test_the_request_schema_need_not_take_a_prompt(self):
        doc = {"components": {"schemas": {
            "LoraInput": {"properties": {"path": {}}},
            "FabricInput": {"properties": {"image_url": {}, "audio_url": {}, "resolution": {"$ref": "#/components/schemas/Res"}}},
            "Res": {"enum": ["720p", "480p"]},
        }}}
        props = harness.request_props(doc)
        self.assertEqual({"image_url", "audio_url", "resolution", harness.REQUIRED}, set(props))
        self.assertEqual(["720p", "480p"], props["resolution"]["enum"])


    def test_a_required_input_with_no_default_that_the_board_cannot_fill_is_not_a_candidate(self):
        def doc(required, extra):
            return {"components": {"schemas": {"XInput": {"required": required, "properties": {"image_url": {}, "target_audio_url": {}, "prompt": {}, **extra}}}}}
        lora = harness.request_props(doc(["prompt", "loras"], {"loras": {"type": "array"}}))
        self.assertFalse(harness.takes_still_and_audio(lora))
        mode = harness.request_props(doc(["prompt", "prompt_expansion_mode"], {"prompt_expansion_mode": {"default": "balanced"}}))
        self.assertTrue(harness.takes_still_and_audio(mode))

    def test_a_whole_input_422_is_the_models_refusal_a_field_422_is_ours(self):
        import io
        import urllib.error

        def err(detail):
            return urllib.error.HTTPError("u", 422, "x", {}, io.BytesIO(json.dumps({"detail": [detail]}).encode()))
        self.assertEqual("http_422:input_value_error", harness.model_refusal(err({"loc": ["body"], "type": "input_value_error", "msg": "No face detected in the image."})))
        self.assertIsNone(harness.model_refusal(err({"loc": ["body", "loras"], "type": "missing", "msg": "Field required"})))
        self.assertEqual("http_422:value_error", harness.model_refusal(err({"loc": ["body", "audio_url"], "type": "value_error", "msg": "Audio duration must be between 5 and 900 seconds."})))
        self.assertIsNone(harness.model_refusal(err({"loc": ["body", "resolution"], "type": "value_error", "msg": "bad"})))
        self.assertEqual("http_422:content_policy_violation", harness.model_refusal(err({"loc": ["body"], "type": "content_policy_violation"})))


class InputTests(unittest.TestCase):
    def test_a_prompted_avatar_gets_the_direction_vertical_frame_and_captions_off(self):
        props = {"image_url": {}, "audio_url": {}, "prompt": {}, "aspect_ratio": {"enum": ["16:9", "9:16"]}, "caption": {"type": "boolean"}}
        out = harness.avatar_inputs(props, 6.8, IMG, AUD)
        self.assertEqual("9:16", out["aspect_ratio"])
        self.assertIs(False, out["caption"])
        self.assertTrue(out["prompt"].startswith(harness.DIRECTION))

    def test_a_motion_prompt_gets_the_direction_and_less_movement(self):
        """HeyGen Avatar 6's own fields: it takes no ``prompt``, so the direction never reached it."""
        props = {
            "image_url": {}, "audio_url": {},
            "motion_prompt": {"anyOf": [{"type": "string", "maxLength": 1200}, {"type": "null"}]},
            "motion_expressiveness": {"anyOf": [{"type": "string", "enum": ["default", "less"]}, {"type": "null"}]},
        }
        out = harness.avatar_inputs(props, 5, IMG, AUD)
        self.assertEqual({"image_url": IMG, "audio_url": AUD, "motion_prompt": harness.DIRECTION + harness.clip.SAFE_TAIL, "motion_expressiveness": "less"}, out)

    def test_a_duration_covers_the_whole_line(self):
        out = harness.avatar_inputs({"image_url": {}, "audio_url": {}, "duration": {"enum": ["5", "10"]}}, 6.8, IMG, AUD)
        self.assertEqual("10", out["duration"])
        self.assertEqual(7, harness.avatar_inputs({"image_url": {}, "target_audio_url": {}, "duration": {"type": "integer"}}, 6.8, IMG, AUD)["duration"])

    def test_resolution_is_the_highest_line_count_up_to_1080_in_any_case(self):
        self.assertEqual("1080P", harness.resolution(["480P", "768P", "1080P", "2K"]))
        self.assertEqual("768P", harness.resolution(["480P", "768P", "2K", "4K"]))
        self.assertEqual("4k", harness.resolution(["4k"]))

    def test_no_audio_input_is_refused(self):
        with self.assertRaisesRegex(harness.Refused, "no_still_and_audio_input"):
            harness.avatar_inputs({"image_url": {}}, 5, IMG, AUD)


class CheckTests(unittest.TestCase):
    def test_frames_are_labelled_speaking_or_silent_from_the_lines_spans(self):
        labels = harness.frame_labels(1.0, [[0.0, 0.3], [0.7, 1.0]])
        self.assertEqual(["t=0.12s speaking", "t=0.38s silent", "t=0.62s silent", "t=0.88s speaking"], labels)

    def test_panel_is_a_majority_with_the_median_quality(self):
        v = lambda lips, q, text=False, ident="same": {"on_screen_text": text, "identity": ident, "lips": lips, "quality": q}  # noqa: E731
        self.assertEqual({"no_text": True, "identity": True, "lips": True, "quality": 4}, harness.panel([v("synced", 4), v("synced", 5), v("frozen", 2)]))
        self.assertFalse(harness.panel([v("frozen", 2), v("off", 1), v("synced", 4)])["lips"])
        self.assertIsNone(harness.panel([v("synced", 4), None, None]))

    def test_a_short_or_silent_or_landscape_clip_fails_format(self):
        ok = {"width": 720, "height": 1280, "audio": True, "seconds": 6.7}
        self.assertTrue(harness.format_ok(ok, 6.8))
        self.assertFalse(harness.format_ok({**ok, "seconds": 5.0}, 6.8))
        self.assertFalse(harness.format_ok({**ok, "audio": False}, 6.8))
        self.assertFalse(harness.format_ok({**ok, "width": 1280, "height": 720}, 6.8))

    def test_a_line_failure_fails_the_clip_even_when_the_panel_cannot_decide(self):
        self.assertEqual((False, False), harness.verdict({"format": True, "line": False, "no_text": None}))
        self.assertEqual((False, True), harness.verdict({"format": True, "line": True, "no_text": None}))
        self.assertEqual((True, False), harness.verdict({"format": True, "line": True, "no_text": True, "identity": True, "lips": True}))
        self.assertEqual((False, False), harness.verdict({"format": True, "line": True, "no_text": True, "identity": True, "lips": False}))


class RowTests(unittest.TestCase):
    def _clip(self, passed, quality=5, error=False):
        return {"still_id": "felt", "line_id": "calm", "passed": passed, "error": error, "delivered": True, "quality": quality, "seconds_to_video": 30.0}

    def test_the_score_weights_passing_clips_by_quality_and_failing_ones_at_zero(self):
        clips = [self._clip(True, 5)] * 6 + [self._clip(True, 3), self._clip(False, 4)]
        row = harness.summarize({"endpoint": "veed/fabric-1.0", "name": "Fabric 1.0"}, clips, None)
        self.assertEqual(0.875, row["pass_rate"])
        self.assertEqual(round((6 + 0.6) / 8, 4), row["score"])
        self.assertLessEqual(row["score"], row["pass_rate"])

    def test_more_than_one_unjudged_clip_excludes_the_row(self):
        clips = [self._clip(True)] * 6 + [self._clip(False, error=True)] * 2
        self.assertTrue(harness.summarize({"endpoint": "a/b", "name": "A"}, clips, None)["excluded"])

    def test_passers_rank_by_score_and_need_seven_of_eight(self):
        rows = [
            {"endpoint": "a/x", "score": 0.6, "pass_rate": 1.0, "excluded": False},
            {"endpoint": "b/x", "score": 0.8, "pass_rate": 0.875, "excluded": False},
            {"endpoint": "c/x", "score": 0.7, "pass_rate": 0.75, "excluded": False},
            {"endpoint": "d/x", "score": 0.9, "pass_rate": 1.0, "excluded": False},  # no longer on fal
        ]
        found = [{"endpoint": e} for e in ("a/x", "b/x", "c/x")]
        self.assertEqual(["b/x", "a/x"], [r["endpoint"] for r in harness.passers({"models": rows}, found)])

    def test_a_weekly_run_scores_only_new_and_retryable_endpoints(self):
        results = {"models": [{"endpoint": "a/x", "excluded": False}, {"endpoint": "b/x", "excluded": True, "attempts": 1}, {"endpoint": "c/x", "excluded": True, "attempts": 3}]}
        found = [{"endpoint": e} for e in ("a/x", "b/x", "c/x", "d/x")]
        self.assertEqual(["b/x", "d/x"], [c["endpoint"] for c in harness.clip.pick(results, found, set(), rescore=False)])
        self.assertEqual(["a/x"], [c["endpoint"] for c in harness.clip.pick(results, found, {"a/x"}, rescore=False)])

    def test_prices_are_due_when_missing_failed_or_old(self):
        bill = lambda at, ok=True: {"tasks": [{"task_id": "r", "usd": None, "seconds": 6.0, "wall_s": 90.0, "ok": ok}], "billed_at": at}  # noqa: E731
        row = lambda e, b: {"endpoint": e, "score": 0.8, "pass_rate": 1.0, "excluded": False, **({"billing": b} if b else {})}  # noqa: E731
        results = {"models": [row("a/x", None), row("b/x", bill("2026-11-14T00:00:00Z", ok=False)), row("c/x", bill("2026-09-01T00:00:00Z")), row("d/x", bill("2026-11-10T00:00:00Z"))]}
        found = [{"endpoint": e} for e in ("a/x", "b/x", "c/x", "d/x")]
        due = harness.due_for_price(results, found, now=datetime(2026, 11, 14, tzinfo=UTC))
        self.assertEqual(["a/x", "b/x", "c/x"], sorted(r["endpoint"] for r in due))

    def test_serving_endpoint_renews_early_even_when_another_model_leads(self):
        now = datetime(2026, 12, 12, tzinfo=UTC)
        bill = {"tasks": [{"task_id": "r", "usd": None, "seconds": 6.0, "wall_s": 90.0, "ok": True}], "billed_at": "2026-11-22T00:00:00Z"}
        rows = [
            {"endpoint": endpoint, "score": score, "pass_rate": pass_rate, "excluded": False, "billing": bill}
            for endpoint, score, pass_rate in (("a/leader", 0.9, 1), ("b/serving", 0.8, 1), ("c/failed", 0.7, 0))
        ]
        found = [{"endpoint": row["endpoint"]} for row in rows]
        results = {"models": rows}
        self.assertEqual([rows[0]], harness.due_for_price(results, found, now=now))
        self.assertEqual([rows[1]], harness.due_for_price(results, found, now=now, endpoint="b/serving"))
        self.assertEqual([], harness.due_for_price(results, found, now=now, endpoint="c/failed"))

    def test_a_changed_prompt_or_item_set_starts_a_new_board(self):
        fresh = harness.empty_results()
        self.assertEqual(fresh["prompt_sha256"], harness.PROMPT_SHA256)
        self.assertEqual("avatar_score", fresh["metric"])


ITEM_SETS = ("items.json", "items-photoreal.json")


class HostTests(unittest.TestCase):
    def test_a_talking_avatar_never_runs_on_kie(self):
        # Legal: a person's likeness never goes to a host with no DPA.
        self.assertNotIn("KIE_API_KEY", (ROOT / ".github/workflows/talking-avatar-board.yml").read_text())
        self.assertNotIn("kie", (BOARD / "harness.py").read_text().lower().replace("never kie", ""))
        row = harness.summarize({"name": "M", "endpoint": "v/m"}, [], None)
        self.assertEqual("fal", row["host"])

    def test_the_resolution_rule_is_the_stylised_boards(self):
        self.assertIs(harness.clip.pick_resolution, harness.resolution)

    def test_each_clip_records_its_fal_task(self):
        spec = harness.items()
        still, line = spec["stills"][0], spec["lines"][0]
        props = {"image_url": {}, "audio_url": {}}

        def run(*_a, task=None, **_k):
            task.update(task_id="req-2", ok=True, wall_s=95.0)
            raise harness.Refused("http_422:content_policy_violation")

        with patch.object(harness.clip, "fal_run", side_effect=run):
            clip = harness.score_clip("v/m", props, still, line, {still["id"]: "u", line["id"]: "a"}, fal_key="k", api_key="k", keep=None)
        self.assertEqual({"task_id": "req-2", "usd": None, "seconds": float(line["seconds"]), "wall_s": 95.0, "ok": True}, clip["task"])

    def test_a_row_no_host_accepted_has_no_billing(self):
        refused = {"still_id": "s", "line_id": "l", "passed": False, "error": False, "delivered": False, "code": "no_still_and_audio_input", "task": harness.clip.new_task(5)}
        with patch.object(harness, "model_inputs", return_value={}), patch.object(harness, "score_clip", return_value=refused), patch.object(harness.clip, "list_price", return_value=None):
            row = harness.score_model({"endpoint": "v/m", "name": "M"}, {}, fal_key="k", api_key="k", concurrency=1, keep=None)
        self.assertNotIn("billing", row)


class ItemTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, harness, "ITEMS", harness.ITEMS)

    def test_stills_and_lines_match_their_pinned_digests(self):
        for name in ITEM_SETS:
            harness.ITEMS = BOARD / name
            self.assertIsNone(harness._verify_items(), name)

    def test_speech_spans_sit_inside_each_line(self):
        for name in ITEM_SETS:
            harness.ITEMS = BOARD / name
            for line in harness.items()["lines"]:
                spans = line["speech"]
                self.assertTrue(all(0 <= a < b <= line["seconds"] for a, b in spans), line["id"])
                self.assertEqual(spans, sorted(spans))

    def test_the_photoreal_set_is_its_own_board(self):
        stylised = harness.empty_results()
        harness.ITEMS = BOARD / "items-photoreal.json"
        photoreal = harness.empty_results()
        self.assertNotEqual(stylised["item_set_sha256"], photoreal["item_set_sha256"])
        self.assertEqual("evalrank-talking-avatar-photoreal", photoreal["datasets"][0]["dataset_id"])
        self.assertEqual(BOARD, harness.stills_dir())
        self.assertTrue(any("voice" in line for line in harness.items()["lines"]), "one line in a non-stock voice")

    def test_the_published_board_is_consistent_with_its_clips(self):
        for items_name, results_name in (("items.json", "results.json"), ("items-photoreal.json", "results-photoreal.json")):
            path = BOARD / results_name
            if path.exists():
                self._consistent(BOARD / items_name, json.loads(path.read_text(encoding="utf-8")))

    def test_a_gpu_row_prices_a_reel_warm_and_cold(self):
        path = BOARD / "results-photoreal.json"
        rows = [r for r in json.loads(path.read_text(encoding="utf-8"))["models"] if "gpu" in r] if path.exists() else []
        for row in rows:
            g = row["gpu"]
            warm = harness.REEL_SECONDS * g["gpu_seconds_per_video_second"] * g["usd_per_gpu_second"]
            self.assertAlmostEqual(g["usd_per_reel_30s_warm"], warm, delta=0.01)
            self.assertGreater(g["usd_per_reel_30s_cold"], g["usd_per_reel_30s_warm"])
            self.assertNotIn("billing", row, "a GPU row is never read as a fal bill")

    def _consistent(self, items_path, board):
        self.assertEqual(hashlib.sha256(items_path.read_bytes()).hexdigest(), board["datasets"][0]["sha256"])
        for row in board["models"]:
            judged = [c for c in row["clip_results"] if not c["error"]]
            self.assertEqual(row["passed"], sum(c["passed"] for c in judged), row["endpoint"])
            self.assertEqual(row["excluded"], row["errors"] > harness.MAX_ERRORS, row["endpoint"])
            if judged:
                self.assertAlmostEqual(row["pass_rate"], row["passed"] / len(judged), places=4)
                self.assertLessEqual(row["score"], row["pass_rate"])


if __name__ == "__main__":
    unittest.main()

"""The stylised-clip board harness: input shaping, checks, panel, scoring, items and the board file."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "stylised-clip"
_SPEC = importlib.util.spec_from_file_location("stylised_clip_harness", BOARD / "harness.py")
harness = importlib.util.module_from_spec(_SPEC)
sys.modules["stylised_clip_harness"] = harness
_SPEC.loader.exec_module(harness)

URL = "https://v3b.fal.media/files/still.png"


def setUpModule():
    """Every model is the newest of its line here; ``test_newest.py`` checks that rule."""
    stand_in = patch.object(harness.newest, "only", side_effect=lambda found, *, key: list(found))
    stand_in.start()
    unittest.addModuleCleanup(stand_in.stop)


class FalInputTests(unittest.TestCase):
    def test_gemini_omni_takes_vertical_1080p_and_an_integer_duration(self):
        props = {
            "image_url": {"type": "string"},
            "aspect_ratio": {"enum": ["16:9", "9:16"]},
            "resolution": {"enum": ["360p", "720p", "1080p", "4k"]},
            "duration": {"type": "integer"},
        }
        self.assertEqual(
            {"image_url": URL, "aspect_ratio": "9:16", "resolution": "1080p", "duration": 5},
            harness.fal_inputs(props, 5, URL),
        )

    def test_an_enum_duration_rounds_up_so_a_clip_never_ends_early(self):
        props = {"image_url": {}, "duration": {"enum": ["5", "10", "15"]}, "generate_audio": {"type": "boolean"}}
        self.assertEqual({"image_url": URL, "duration": "10", "generate_audio": True}, harness.fal_inputs(props, 6, URL))
        self.assertEqual("5", harness.fal_inputs(props, 5, URL)["duration"])

    def test_a_clip_no_allowed_length_covers_is_refused_never_cut_short(self):
        with self.assertRaisesRegex(harness.Refused, "unsupported_duration"):
            harness.fal_inputs({"image_url": {}, "duration": {"enum": ["5", "10", "15"]}}, 20, URL)
        with self.assertRaisesRegex(harness.Refused, "unsupported_duration"):
            harness.fal_inputs({"image_url": {}, "duration": {"type": "integer", "maximum": 10}}, 10.5, URL)
        with self.assertRaisesRegex(harness.Refused, "no_numeric_duration"):
            harness.fal_inputs({"image_url": {}, "duration": {"enum": ["auto"]}}, 5, URL)

    def test_a_free_length_is_raised_to_the_minimum_and_rounded_up_unless_a_number(self):
        shape = lambda dur, seconds: harness.fal_inputs({"image_url": {}, "duration": dur}, seconds, URL)["duration"]  # noqa: E731
        self.assertEqual(5, shape({"type": "integer", "minimum": 5}, 2))
        self.assertEqual(5, shape({"type": "integer"}, 4.2))
        self.assertEqual(4.2, shape({"type": "number", "minimum": 2}, 4.2))
        self.assertEqual(2.5, shape({"type": "number", "minimum": 2.5}, 1))
        self.assertEqual("6", shape({"type": "string", "minimum": 5.5}, 2))

    def test_an_uppercase_resolution_enum_sends_the_highest_up_to_1080(self):
        # B1: MiniMax H3 offers 480P/768P/2K/4K; a case-sensitive match fell back to 480P.
        self.assertEqual("768P", harness.pick_resolution(["480P", "768P", "2K", "4K"]))
        self.assertEqual("1080p", harness.pick_resolution(["360p", "720p", "1080p", "4k"]))
        self.assertEqual("2K", harness.pick_resolution(["2K", "4K"]))
        props = {"image_url": {}, "resolution": {"enum": ["480P", "768P", "2K", "4K"]}}
        self.assertEqual("768P", harness.fal_inputs(props, 5, URL)["resolution"])

    def test_a_start_image_model_with_adaptive_aspect_and_an_audio_flag(self):
        props = {
            "start_image_url": {},
            "aspect_ratio": {"enum": ["adaptive", "16:9", "4:3"]},
            "resolution": {"enum": ["480p", "720p"]},
            "duration": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
            "audio": {"type": "boolean"},
        }
        self.assertEqual(
            {"start_image_url": URL, "aspect_ratio": "adaptive", "resolution": "720p", "duration": 5, "audio": True},
            harness.fal_inputs(props, 5, URL),
        )

    def test_no_still_input_or_no_vertical_frame_is_refused(self):
        with self.assertRaisesRegex(harness.Refused, "no_image_input"):
            harness.fal_inputs({"prompt": {}}, 5, URL)
        with self.assertRaisesRegex(harness.Refused, "no_vertical"):
            harness.fal_inputs({"image_url": {}, "aspect_ratio": {"enum": ["16:9", "1:1"]}}, 5, URL)


class CheckTests(unittest.TestCase):
    def test_word_error_rate_ignores_case_and_punctuation(self):
        self.assertEqual(0.0, harness.wer("Wait. It wrote the tests too?", " wait, it wrote the tests, too"))
        self.assertAlmostEqual(1 / 6, harness.wer("Wait. It wrote the tests too?", "Wait, it wrote the test too?"))
        self.assertEqual(1.0, harness.wer("Three customers", ""))
        self.assertLessEqual(harness.wer("Three customers signed up while I was asleep!", "Three customers signed up up while I was asleep"), harness.MAX_WER)

    def test_format_needs_portrait_audio_and_length(self):
        good = {"width": 1080, "height": 1920, "audio": True, "seconds": 5.0}
        self.assertTrue(harness.format_ok(good))
        self.assertFalse(harness.format_ok({**good, "audio": False}))
        self.assertFalse(harness.format_ok({**good, "width": 1920, "height": 1080}))
        self.assertFalse(harness.format_ok({**good, "seconds": 3.0}))

    def test_panel_is_a_majority_of_the_judges_that_answered(self):
        text = {"on_screen_text": True, "identity": "same", "notes": ""}
        clean = {"on_screen_text": False, "identity": "same", "notes": ""}
        changed = {"on_screen_text": False, "identity": "changed", "notes": ""}
        self.assertEqual({"no_text": False, "identity": True}, harness.panel([text, text, clean]))
        self.assertEqual({"no_text": True, "identity": False}, harness.panel([changed, changed, None]))
        self.assertIsNone(harness.panel([clean, None, None]))


def _clip(passed=True, *, delivered=True, error=False, code=None):
    clip = {"still_id": "felt", "line_id": "calm", "passed": passed, "error": error, "delivered": delivered}
    if delivered and not error:
        clip.update(format=True, line=True, no_text=passed, identity=True, wer=0.0, transcript="x", seconds_to_video=40.0)
    if code:
        clip["code"] = code
    return clip


class ScoringTests(unittest.TestCase):
    def test_a_refusal_is_a_failed_clip_not_an_error(self):
        clips = [_clip()] * 6 + [_clip(False, delivered=False, code="http_422:content_policy_violation")] * 2
        row = harness.summarize("vendor/model/image-to-video", "Model 1", clips, None)
        self.assertEqual(0.75, row["score"])
        self.assertEqual(["http_422:content_policy_violation"], row["refusals"])
        self.assertEqual(6, row["check_passes"]["delivered"])
        self.assertEqual(6, row["check_passes"]["line"])
        self.assertFalse(row["excluded"])

    def test_more_than_one_unjudged_clip_excludes_the_row(self):
        clips = [_clip()] * 6 + [_clip(False, error=True, code="URLError")] * 2
        row = harness.summarize("vendor/model/image-to-video", "Model 1", clips, None)
        self.assertTrue(row["excluded"])
        self.assertEqual(1.0, row["score"])

    def test_a_changed_prompt_or_item_set_starts_a_new_board(self):
        path = BOARD / "results.json"
        current = json.loads(path.read_text(encoding="utf-8"))
        fresh = harness.empty_results()
        for key in harness.IDENTITY:
            self.assertEqual(fresh[key], current[key], key)


class ItemTests(unittest.TestCase):
    def test_stills_match_their_pinned_digests(self):
        for still in harness.items()["stills"]:
            self.assertEqual(still["sha256"], hashlib.sha256((BOARD / still["file"]).read_bytes()).hexdigest())



DISCOVERY = json.loads((ROOT / "tests" / "fixtures" / "stylised_clip_discovery.json").read_text(encoding="utf-8"))
#: The hand-reviewed name map this matcher replaced (2026-11-14): every pair must still join.
REVIEWED = {
    "Gemini Omni 1.2 Flash": "google/gemini-omni-flash/v1.2/image-to-video",
    "MiniMax H3": "minimax/h3/image-to-video",
    "Dreamina Seedance 2.5 (720p)": "bytedance/seedance-2.5/us/image-to-video",
    "Gemini Omni 1.1 Flash": "google/gemini-omni-flash/v1.1/image-to-video",
    "Wan 3.0": "alibaba/wan-3.0/image-to-video",
    "Dreamina Seedance 2.0 (720p)": "bytedance/seedance-2.0/us/image-to-video",
    "gemini-omni-flash": "google/gemini-omni-flash/image-to-video",
    "Grok Imagine Video 1.5 (720p)": "xai/grok-imagine-video/v1.5/image-to-video",
    "FLUX 3 Video (20260811)": "blackforestlabs/flux-3/image-to-video",
    "HappyHorse 1.0": "alibaba/happy-horse/image-to-video",
    "Wan 2.7": "fal-ai/wan/v2.7/image-to-video",
    "Grok Imagine Video (720p)": "xai/grok-imagine-video/image-to-video",
    "Vidu Q3 Pro": "fal-ai/vidu/q3/image-to-video",
    "Kling 3.0 Pro": "fal-ai/kling-video/v3/pro/image-to-video",
    "Wan 2.6": "wan/v2.6/image-to-video",
    "PixVerse V5.6": "fal-ai/pixverse/v5.6/image-to-video",
    "Hailuo 2.3": "fal-ai/minimax/hailuo-2.3/pro/image-to-video",
}


class DiscoveryTests(unittest.TestCase):
    def _match(self, name):
        org = next(r["organization"] for r in DISCOVERY["arena"] if r["model_name"] == name)
        return harness.match_endpoint(name, org, DISCOVERY["fal"])

    def test_every_reviewed_pair_joins(self):
        for name, endpoint in REVIEWED.items():
            self.assertEqual(endpoint, self._match(name), name)

    def test_lookalikes_do_not_join(self):
        # Each was a wrong join in the prototype: one model would take another's arena rank.
        for name in ("SkyReels V4", "Veo 3", "Veo 3 (Audio)", "Veo 2", "Seedance 1.5 Pro", "Seedance 1.0 Lite", "HunyuanVideo 1.5", "P-Video"):
            self.assertIsNone(self._match(name), name)

    def test_join_is_best_ranked_first_and_one_name_per_endpoint(self):
        rows = harness.join(DISCOVERY["arena"], DISCOVERY["fal"])
        self.assertEqual([r["arena_rank"] for r in rows], sorted(r["arena_rank"] for r in rows))
        self.assertEqual(len(rows), len({r["endpoint"] for r in rows}))
        grok = [r["arena_name"] for r in rows if r["endpoint"] == "xai/grok-imagine-video/image-to-video"]
        self.assertEqual(["Grok Imagine Video (720p)"], grok)


def _bill(at, usd=0.25):
    return {"tasks": [{"task_id": "req-1", "usd": usd, "seconds": 5.04, "wall_s": 61.0, "ok": True}], "billed_at": at}


class PriceTests(unittest.TestCase):
    CANDIDATES = [{"endpoint": e, "arena_name": e, "arena_rank": r} for r, e in enumerate(("top", "pick", "low", "fail"), 1)]

    def _results(self, billing=None):
        row = lambda e, score: {"endpoint": e, "excluded": False, "score": score, "billing": billing}
        return {"models": [row("pick", 0.875), row("low", 1.0), row("fail", 0.5)]}

    def test_discovery_visits_lower_ranked_challengers_within_the_weekly_cap(self):
        results = self._results()
        results["models"] = results["models"][:1]
        def next_batch():
            return harness.pick(results, self.CANDIDATES, set(), rescore=False, max_models=2)

        batch = next_batch()
        self.assertEqual(["top", "low"], [c["endpoint"] for c in batch])
        results["models"].extend(dict(c, excluded=False, score=1.0) for c in batch)
        self.assertEqual(["fail"], [c["endpoint"] for c in next_batch()])

    def test_prices_are_due_when_missing_failed_or_old(self):
        from datetime import UTC, datetime
        now = datetime(2026, 12, 30, tzinfo=UTC)
        fresh = _bill("2026-12-20T00:00:00Z")
        self.assertEqual(["pick", "low"], [r["endpoint"] for r in harness.due_for_price(self._results(), self.CANDIDATES, now=now)])
        self.assertEqual([], harness.due_for_price(self._results(fresh), self.CANDIDATES, now=now))
        unpriced = {**fresh, "tasks": [{**fresh["tasks"][0], "usd": None}]}
        self.assertEqual([], harness.due_for_price(self._results(unpriced), self.CANDIDATES, now=now), "a fal task is priced by its reader")
        failed = {**fresh, "tasks": [{**fresh["tasks"][0], "ok": False}]}
        self.assertEqual(2, len(harness.due_for_price(self._results(failed), self.CANDIDATES, now=now)))
        self.assertEqual(2, len(harness.due_for_price(self._results(_bill("2026-11-01T00:00:00Z")), self.CANDIDATES, now=now)))

    def test_dispatch_uses_latest_results_and_defaults_to_a_single_leader(self):
        workflow = (ROOT / ".github/workflows/stylised-clip-board.yml").read_text()
        self.assertIn("if: github.ref == 'refs/heads/main'", workflow)
        checkout = workflow.split("uses: actions/checkout@", 1)[1].split("- uses:", 1)[0]
        self.assertIn("ref: refs/heads/main", checkout)
        self.assertIn("default: false", workflow.split("full_board:", 1)[1].split("permissions:", 1)[0])
        self.assertIn("if: github.event_name == 'schedule' || inputs.full_board", workflow)
        self.assertIn("github.event_name == 'schedule' && '--max-models 1' || '--leader-only'", workflow)

    def test_only_the_leader_renews_before_the_next_weekly_run(self):
        from datetime import UTC, datetime, timedelta
        start = datetime(2026, 11, 14, 20, tzinfo=UTC)
        results = self._results(_bill("2026-11-14T20:00:00Z"))

        def due(at, leader_only=False):
            return [row["endpoint"] for row in harness.due_for_price(
                results, self.CANDIDATES, now=at, leader_only=leader_only
            )]

        self.assertEqual([], due(start + timedelta(days=20, seconds=-1)))
        self.assertEqual(["pick"], due(start + timedelta(days=20)))
        self.assertEqual(["pick"], due(datetime(2026, 12, 8, 8, tzinfo=UTC)))
        expired = start + timedelta(days=28)
        self.assertEqual(["pick", "low"], due(expired))
        self.assertEqual(["pick"], due(expired, leader_only=True))
        results["models"][0]["billing"] = _bill("2026-12-12T20:00:00Z")
        self.assertEqual([], due(expired, leader_only=True))
        self.assertEqual(["low"], due(expired))

    def test_failed_renewal_is_reported_without_retrying_or_charging_for_the_next_passer(self):
        with (
            patch.dict(harness.os.environ, FAL_API_KEY="test:key", OPENROUTER_API_KEY="test"),
            patch.object(harness, "load_results", return_value=self._results()),
            patch.object(harness, "candidates", return_value=self.CANDIDATES),
            patch.object(harness, "upload", return_value=URL),
            patch.object(harness, "reprice_row", side_effect=TimeoutError) as reprice,
        ):
            self.assertNotEqual(0, harness.main(["reprice", "--results", "unused.json", "--leader-only"]))
            reprice.assert_called_once()
            self.assertEqual("pick", reprice.call_args.args[0]["endpoint"])


class PickTests(unittest.TestCase):
    CANDIDATES = [{"endpoint": e, "arena_name": e} for e in ("new", "good", "flaky", "stuck")]
    RESULTS = {"models": [
        {"endpoint": "good", "excluded": False},
        {"endpoint": "flaky", "excluded": True, "attempts": 2},
        {"endpoint": "stuck", "excluded": True, "attempts": 3},
    ]}

    def _pick(self, **kwargs):
        return [c["endpoint"] for c in harness.pick(self.RESULTS, self.CANDIDATES, set(), **kwargs)]

    def test_a_weekly_run_scores_only_new_and_retryable_models(self):
        self.assertEqual(["new", "flaky"], self._pick(rescore=False))

    def test_naming_a_model_or_rescore_spends_on_purpose(self):
        self.assertEqual(["stuck"], [c["endpoint"] for c in harness.pick(self.RESULTS, self.CANDIDATES, {"stuck"}, rescore=False)])
        self.assertEqual(4, len(self._pick(rescore=True)))

    def test_two_crashing_candidates_release_both_weekly_slots_after_three_runs(self):
        found = [{"endpoint": e} for e in ("a", "b", "c")]
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(harness.os.environ, FAL_API_KEY="test:key", OPENROUTER_API_KEY="test"),
            patch.object(harness, "candidates", return_value=found),
            patch.object(harness, "upload", return_value=URL),
            patch.object(harness, "score_model", side_effect=TimeoutError) as score,
        ):
            path = Path(directory) / "results.json"
            args = ["run", "--results", str(path), "--keep-board", "--max-models", "2"]
            for _ in range(3):
                self.assertEqual(1, harness.main(args))
            self.assertEqual(6, score.call_count)
            failed = harness.load_results(path)
            self.assertEqual([], failed["models"])
            self.assertIsNone(failed["updated_at"])
            score.reset_mock()
            score.side_effect = None
            score.return_value = {"endpoint": "c", "excluded": False, "score": 1}
            self.assertEqual(0, harness.main(args))
            self.assertEqual(["c"], [call.args[0]["endpoint"] for call in score.call_args_list])
            self.assertEqual(0, harness.main(args))
            score.assert_called_once()

    def test_exclusions_and_exceptions_share_one_budget(self):
        results = {**self.RESULTS, "failed_attempts": {"flaky": 1}}
        todo = harness.pick(results, self.CANDIDATES, set(), rescore=False)
        self.assertEqual(["new"], [row["endpoint"] for row in todo])

    def test_attempts_count_only_consecutive_exclusions(self):
        self.assertEqual(3, harness.attempts(self.RESULTS, self.RESULTS["models"][1]))
        self.assertEqual(1, harness.attempts(self.RESULTS, self.RESULTS["models"][0]))
        self.assertEqual(1, harness.attempts(self.RESULTS, {"endpoint": "new"}))


class BoardFileTests(unittest.TestCase):
    def test_every_row_is_consistent_with_its_clips(self):
        board = json.loads((BOARD / "results.json").read_text(encoding="utf-8"))
        self.assertEqual("evalrank_stylised_clip_board", board["object"])
        self.assertEqual("clip_pass_rate", board["metric"])
        for row in board["models"]:
            if row["endpoint"] in REVIEWED.values():
                self.assertIn(row["model"], REVIEWED)
            judged = [c for c in row["clip_results"] if not c["error"]]
            self.assertEqual(row["passed"], sum(c["passed"] for c in judged))
            self.assertEqual(row["score"], round(row["passed"] / len(judged), 4) if judged else 0.0)
            self.assertEqual(row["excluded"], row["errors"] > harness.MAX_ERRORS)
            self.assertTrue(0.0 <= row["score"] <= 1.0)

    def test_every_media_board_row_names_its_host_and_bills_per_task(self):
        # The format consumers decode: host fal|kie, billing.tasks, no usage window.
        for name in ("stylised-clip/results.json", "talking-avatar/results.json", "talking-avatar/results-photoreal.json",
                     "mesh-generation/results.json", "sound-generation/results.json"):
            for row in json.loads((ROOT / "boards" / name).read_text(encoding="utf-8"))["models"]:
                with self.subTest(board=name, row=row["endpoint"]):
                    if "gpu" in row:
                        self.assertNotIn("host", row)
                        self.assertNotIn("billing", row)
                        continue
                    self.assertIn(row["host"], {"fal", "kie"})
                    if name.startswith("talking-avatar"):
                        self.assertEqual("fal", row["host"])
                    bill = row.get("billing")
                    if bill is not None:
                        self.assertEqual({"tasks", "billed_at"}, set(bill))
                        for task in bill["tasks"]:
                            self.assertEqual(set(harness.TASK_FIELDS), set(task))


def _http_error(code, detail):
    import io
    import urllib.error

    body = json.dumps({"detail": detail}).encode()
    return urllib.error.HTTPError("https://queue.fal.run/x", code, "err", {}, io.BytesIO(body))


class FalRunTests(unittest.TestCase):
    def _run_with(self, error):
        original = harness._fetch

        def boom(url, **_kwargs):
            raise error

        harness._fetch = boom
        try:
            return harness.fal_run("key", "vendor/model", {"prompt": "x"})
        finally:
            harness._fetch = original

    def test_content_policy_and_could_not_generate_are_the_models_refusals(self):
        with self.assertRaisesRegex(harness.Refused, "content_policy_violation"):
            self._run_with(_http_error(422, [{"type": "content_policy_violation", "msg": "likeness"}]))
        with self.assertRaisesRegex(harness.Refused, "invalid_request"):
            self._run_with(_http_error(422, [{"type": "invalid_request", "msg": "Could not generate a video with the given inputs."}]))

    def test_our_own_failures_are_errors_never_a_published_fail(self):
        import urllib.error

        for error in (
            _http_error(403, "User is locked. Reason: Exhausted balance."),
            _http_error(401, "bad key"),
            _http_error(422, [{"type": "literal_error", "loc": ["body", "aspect_ratio"]}]),
        ):
            with self.assertRaises(urllib.error.HTTPError):
                self._run_with(error)

    def test_schema_refs_resolve_and_the_request_schema_takes_a_prompt(self):
        doc = {"components": {"schemas": {
            "LoraInput": {"properties": {"path": {}}},
            "VideoInput": {"properties": {
                "prompt": {}, "image_url": {},
                "aspect_ratio": {"allOf": [{"$ref": "#/components/schemas/Aspect"}], "default": "16:9"},
            }},
            "Aspect": {"enum": ["16:9", "9:16"]},
        }}}
        props = harness.resolve_props(doc)
        self.assertEqual(["16:9", "9:16"], props["aspect_ratio"]["enum"])
        self.assertEqual("9:16", harness.fal_inputs(props, 5, URL)["aspect_ratio"])


class ClipTests(unittest.TestCase):
    def test_a_line_failure_fails_the_clip_even_when_the_panel_cannot_decide(self):
        original_run, original_fetch, original_check = harness.fal_run, harness._fetch, harness.check_clip
        harness.fal_run = lambda *a, **k: {"video": {"url": "https://v3b.fal.media/c.mp4"}}
        harness._fetch = lambda *a, **k: b"mp4"
        base = {"format": True, "line": False, "no_text": None, "identity": None, "transcript": "", "wer": 1.0, "judges_answered": 0, "verdicts": [], "probe": {}}
        harness.check_clip = lambda *a, **k: dict(base)
        still = harness.items()["stills"][0]
        line = harness.items()["lines"][0]
        props = {"image_url": {}, "duration": {"type": "integer"}}
        try:
            clip = harness.score_clip("vendor/model", props, still, line, URL, 5, fal_key="k", api_key="k")
            self.assertFalse(clip["passed"])
            self.assertFalse(clip["error"])
            base["line"] = True
            clip = harness.score_clip("vendor/model", props, still, line, URL, 5, fal_key="k", api_key="k")
            self.assertTrue(clip["error"])
        finally:
            harness.fal_run, harness._fetch, harness.check_clip = original_run, original_fetch, original_check


PARITY = ROOT / "tests" / "fixtures" / "media_shaping_parity.json"


class ShapingParityTests(unittest.TestCase):
    """The board scores exactly the request the product sends: both codebases assert the same cases."""

    @unittest.skipUnless(PARITY.exists(), "tests/fixtures/media_shaping_parity.json (the shared shaping cases) is not copied in yet")
    def test_shaping_matches_the_shared_parity_cases(self):
        cases = json.loads(PARITY.read_text(encoding="utf-8"))["cases"]
        self.assertTrue(cases, "an empty parity file checks nothing")
        for case in cases:
            with self.subTest(case["name"]):
                self.assertEqual("clip", case.get("kind", "clip"))
                if case.get("refuse"):
                    with self.assertRaises(harness.Refused) as caught:
                        harness.fal_inputs(case["props"], case["seconds"], case["image_url"])
                    if case.get("reason"):
                        self.assertTrue(str(caught.exception).startswith(case["reason"]), str(caught.exception))
                else:
                    self.assertEqual(case["expect"], harness.fal_inputs(case["props"], case["seconds"], case["image_url"]))


class BillTests(unittest.TestCase):
    def test_fal_run_records_the_request_id_wall_time_and_success(self):
        replies = iter([
            json.dumps({"request_id": "req-9", "status_url": "https://q/s", "response_url": "https://q/r"}).encode(),
            json.dumps({"status": "COMPLETED"}).encode(),
            json.dumps({"video": {"url": "https://v/c.mp4"}}).encode(),
        ])
        task = harness.new_task(5)
        with patch.object(harness, "_fetch", side_effect=lambda *a, **k: next(replies)):
            harness.fal_run("key", "vendor/model", {"prompt": "x"}, task=task)
        self.assertEqual(("req-9", True, 5), (task["task_id"], task["ok"], task["seconds"]))
        self.assertIsInstance(task["wall_s"], float)

    def test_a_failed_fal_task_keeps_its_id_and_is_not_ok(self):
        replies = iter([
            json.dumps({"request_id": "req-8", "status_url": "https://q/s", "response_url": "https://q/r"}).encode(),
            json.dumps({"status": "FAILED"}).encode(),
        ])
        task = harness.new_task(5)
        with patch.object(harness, "_fetch", side_effect=lambda *a, **k: next(replies)), self.assertRaises(RuntimeError):
            harness.fal_run("key", "vendor/model", {"prompt": "x"}, task=task)
        self.assertEqual(("req-8", False), (task["task_id"], task["ok"]))

    def test_billing_lists_only_accepted_tasks_with_the_five_fields(self):
        tasks = [
            {**harness.new_task(5), "task_id": "a", "ok": True, "wall_s": 60.0, "host": "fal"},
            {**harness.new_task(5), "task_id": "k1", "ok": False, "usd": 0.0, "wall_s": 9.0, "host": "kie"},
            harness.new_task(5),  # refused before any host accepted it: no task
        ]
        with patch.object(harness, "_fetch") as fetch:
            bill = harness.billing(tasks)
        fetch.assert_not_called()  # the board's key cannot read fal bills; the reader prices fal ids
        self.assertEqual(["tasks", "billed_at"], list(bill))
        self.assertEqual(
            [{"task_id": "a", "usd": None, "seconds": 5, "wall_s": 60.0, "ok": True},
             {"task_id": "k1", "usd": 0.0, "seconds": 5, "wall_s": 9.0, "ok": False}],
            bill["tasks"],
        )
        self.assertTrue(harness.ran_ok({"billing": bill}))
        self.assertFalse(harness.ran_ok({"billing": harness.billing(tasks[1:])}))

    def test_a_renewal_merges_when_its_clip_ran_without_a_bill(self):
        row = {"model": "M", "host": "fal", "endpoint": "v/m", "score": 1.0, "excluded": False}

        def gen(_host, _endpoint, _props, _prompt, _url, _seconds, task, **_k):
            task.update(task_id="req-7", ok=True, wall_s=50.0)
            return "https://v/c.mp4"

        with (
            patch.object(harness, "model_inputs", return_value={}),
            patch.object(harness, "generate", side_effect=gen),
            patch.object(harness, "_fetch", return_value=b"mp4"),
            patch.object(harness, "probe", return_value={"seconds": 5.04}),
        ):
            renewed = harness.reprice_row(row, URL, fal_key="k")
        self.assertEqual([{"task_id": "req-7", "usd": None, "seconds": 5.04, "wall_s": 50.0, "ok": True}], renewed["billing"]["tasks"])

        def failed(_host, _endpoint, _props, _prompt, _url, _seconds, task, **_k):
            task.update(task_id="req-8", wall_s=50.0)
            raise RuntimeError("fal status FAILED")

        with patch.object(harness, "model_inputs", return_value={}), patch.object(harness, "generate", side_effect=failed), self.assertRaises(RuntimeError):
            harness.reprice_row(row, URL, fal_key="k")

    def test_a_row_no_host_accepted_has_no_billing(self):
        refused = {"still_id": "s", "line_id": "l", "passed": False, "error": False, "delivered": False, "code": "no_vertical", "task": {**harness.new_task(5), "host": "fal"}}
        with (
            patch.object(harness, "model_inputs", return_value={}),
            patch.object(harness, "score_clip", return_value=refused),
            patch.object(harness, "list_price", return_value=None),
        ):
            row = harness.score_model({"endpoint": "v/m", "arena_name": "M", "arena_rank": 1}, {s["id"]: URL for s in harness.items()["stills"]}, fal_key="k", api_key="k", concurrency=1)
        self.assertNotIn("billing", row)
        self.assertEqual({}, harness.row_billing([harness.new_task(5)]))


KIE_PAGE = """# MiniMax H3 Image-to-Video

```yaml
openapi: 3.0.1
paths:
  /api/v1/jobs/createTask:
    post:
      summary: MiniMax H3 Image-to-Video
      description: >-
        Output videos include a stereo audio track.

        key: not a key
      requestBody:
        content:
          application/json:
            schema:
              type: object
              required:
                - model
                - input
              properties:
                model:
                  type: string
                  enum:
                    - minimax-h3/image-to-video
                  x-apidog-enum:
                    - value: minimax-h3/image-to-video
                      name: ''
                input:
                  type: object
                  required:
                    - prompt
                    - duration
                    - mode
                    - multi_shots
                  properties:
                    prompt:
                      type: string
                      description: Video generation prompt, length is between 1 and
                        7000 characters.
                    first_frame_url:
                      type: string
                      format: uri
                    duration:
                      type: integer
                      enum:
                        - 4
                        - 5
                        - 6
                      default: 6
                      minimum: 4
                    resolution:
                      type: string
                      enum: [768P, 2K]
                      default: 2K
                    mode:
                      type: string
                      enum:
                        - std
                        - pro
                    multi_shots:
                      type: boolean
                    sound:
                      type: boolean
```
"""


def _price(slug, description, usd, unit="per second"):
    return {"modelDescription": description, "interfaceType": "video", "creditUnit": unit, "usdPrice": str(usd),
            "anchor": f"https://kie.ai/x?model={slug.replace('/', '%2F')}"}


KIE_PRICES = [
    _price("minimax-h3/image-to-video", "MiniMax H3, image to video, 768p", 0.04),
    _price("minimax-h3/image-to-video", "MiniMax H3, image to video, 2K", 0.065),
    _price("wan/2-6-flash-image-to-video", "wan 2.6 flash, image-to-video, with audio-5.0s-1080p", 0.30, "per video"),
    _price("wan/2-6-flash-image-to-video", "wan 2.6 flash, image-to-video, without audio-5.0s-1080p", 0.15, "per video"),
    _price("wan/2-6-flash-image-to-video", "wan 2.6 flash, image-to-video, with audio-10.0s-1080p", 0.60, "per video"),
    _price("bytedance/seedance-2", "bytedance/seedance-2, 720p no video input", 0.205),
    _price("bytedance/seedance-2", "bytedance/seedance-2, 720p with video input", 0.125),
    _price("kling-3.0-omni/image-to-video", "kling 3.0 omni, image-to-video, 1080p with native audio", 0.126),
]


class KieTests(unittest.TestCase):
    kie = harness.kie

    def test_the_docs_openapi_block_gives_the_model_and_its_input_schema(self):
        models, schema = self.kie.openapi_schema(KIE_PAGE)
        self.assertEqual(["minimax-h3/image-to-video"], models)
        self.assertEqual(["prompt", "duration", "mode", "multi_shots"], schema["required"])
        self.assertEqual([4, 5, 6], schema["properties"]["duration"]["enum"])
        self.assertEqual(["768P", "2K"], schema["properties"]["resolution"]["enum"])
        self.assertEqual("string", schema["properties"]["prompt"]["type"])
        self.assertIsNone(self.kie.openapi_schema("no yaml here"))

    def test_kie_shaping_is_the_fal_rules_under_kies_names(self):
        _, schema = self.kie.openapi_schema(KIE_PAGE)
        self.assertEqual(
            {"first_frame_url": URL, "resolution": "768P", "duration": 5, "sound": True, "mode": "pro", "multi_shots": False},
            self.kie.kie_inputs(schema, 4.2, URL, hints=self.kie.hints("Kling 3.0 Pro")),
        )
        with self.assertRaisesRegex(harness.Refused, "unfillable_input:mode"):
            self.kie.kie_inputs(schema, 5, URL)
        with self.assertRaisesRegex(harness.Refused, "unsupported_duration"):
            self.kie.kie_inputs(schema, 7, URL, hints=("pro",))
        listed = {"properties": {"image_urls": {"type": "array"}, "aspect_ratio": {"enum": ["16:9", "9:16"]}}, "required": []}
        self.assertEqual({"image_urls": [URL], "aspect_ratio": "9:16"}, self.kie.kie_inputs(listed, 5, URL))

    def test_bounds_stated_only_in_prose_reach_the_shaping_rule(self):
        # Kie Grok Imagine says "(Minimum: 6, Maximum: 30, Step: 1)" only in its description;
        # without the floor every 5 s clip was refused (8/8 errors on the board).
        page = KIE_PAGE.replace(
            "duration:\n                      type: integer\n                      enum:\n                        - 4\n                        - 5\n                        - 6\n                      default: 6\n                      minimum: 4",
            "duration:\n                      type: string\n                      description: 'Length (6-30). (Minimum: 6, Maximum: 30, Step: 1)'",
        )
        _, schema = self.kie.openapi_schema(page)
        self.assertEqual((6, 30), (schema["properties"]["duration"]["minimum"], schema["properties"]["duration"]["maximum"]))
        self.assertEqual("6", self.kie.kie_inputs({**schema, "required": []}, 5, URL)["duration"])
        _, stated = self.kie.openapi_schema(KIE_PAGE)
        self.assertEqual(4, stated["properties"]["duration"]["minimum"])

    def test_the_list_price_is_the_dearest_row_that_fits_the_clip(self):
        usd = self.kie.clip_usd
        self.assertEqual(0.2, usd(KIE_PRICES, "minimax-h3/image-to-video", {"resolution": "768P", "duration": 5}, 5))
        self.assertEqual(0.3, usd(KIE_PRICES, "wan/2-6-flash-image-to-video", {"resolution": "1080p", "duration": "5", "generate_audio": True}, 5))
        self.assertEqual(0.15, usd(KIE_PRICES, "wan/2-6-flash-image-to-video", {"resolution": "1080p", "duration": "5"}, 5))
        self.assertIsNone(usd(KIE_PRICES, "wan/2-6-flash-image-to-video", {"duration": "15"}, 5))
        self.assertAlmostEqual(1.025, usd(KIE_PRICES, "bytedance/seedance-2", {"resolution": "720p", "duration": 5}, 5))
        self.assertIsNone(usd(KIE_PRICES, "unknown/model", {}, 5))

    def test_the_join_never_hands_a_sibling_model_the_rank(self):
        slugs = sorted({self.kie.slug_of(r) for r in KIE_PRICES})
        self.assertEqual("minimax-h3/image-to-video", self.kie.match("MiniMax H3", "minimax", slugs, "minimax/h3/image-to-video"))
        self.assertIsNone(self.kie.match("Kling 3.0 Pro", "kling", slugs, "fal-ai/kling-video/v3/pro/image-to-video"))
        self.assertEqual("wan/2-6-flash-image-to-video", self.kie.match("Wan 2.6 Flash", "alibaba", slugs, "wan/v2.6/flash/image-to-video"))
        self.assertIsNone(self.kie.match("Wan 2.6", "alibaba", slugs, "wan/v2.6/image-to-video"))

    def test_a_kie_offer_is_boarded_only_below_the_models_fal_price(self):
        _, schema = self.kie.openapi_schema(KIE_PAGE)
        schema = {**schema, "required": ["prompt", "duration"]}
        found = [{"arena_name": "MiniMax H3", "endpoint": "minimax/h3/image-to-video", "arena_rank": 3, "organization": "minimax"}]

        def offers(fal_row):
            with patch.object(self.kie, "input_schema", return_value=schema):
                return self.kie.candidates(found, {"models": [fal_row] if fal_row else []}, seconds=5, prices=KIE_PRICES)

        listed = lambda usd, unit: {"endpoint": "minimax/h3/image-to-video", "list_price": {"unit_price": usd, "unit": unit, "currency": "USD"}}  # noqa: E731
        (offer,) = offers(listed(0.05, "seconds"))
        self.assertEqual(("kie", "minimax-h3/image-to-video", "MiniMax H3", 3), (offer["host"], offer["endpoint"], offer["arena_name"], offer["arena_rank"]))
        self.assertEqual((0.2, 0.25), (offer["kie_clip_usd"], offer["fal_clip_usd"]))
        self.assertEqual({"unit_price": 0.2, "unit": "clip", "currency": "USD"}, self.kie.list_price(offer))
        self.assertEqual([], offers(listed(0.04, "seconds")), "equal is not cheaper")
        self.assertEqual(1, len(offers(listed(0.3, "videos"))), "a per-video price is the clip's price")
        billed = listed(0.3, "videos") | {"billing": _bill("2026-12-15T00:00:00Z", usd=0.1)}
        self.assertEqual(0.3, offers(billed)[0]["fal_clip_usd"], "the fal price is the list price, never a task line")
        self.assertEqual([], offers(listed(1.0, "credits")), "an unclear unit is no price: nothing boarded on a guess")
        self.assertEqual([], offers(None), "no fal price yet: nothing to beat")

    def _replies(self, *bodies):
        it = iter(json.dumps(b).encode() for b in bodies)
        return patch.object(harness, "_fetch", side_effect=lambda *a, **k: next(it))

    def test_a_kie_task_is_billed_from_its_credits(self):
        task = harness.new_task(5)
        with self._replies(
            {"code": 200, "data": {"taskId": "t1"}},
            {"code": 200, "data": {"state": "generating"}},
            {"code": 200, "data": {"state": "success", "creditsConsumed": 40, "resultJson": json.dumps({"resultUrls": ["https://k/c.mp4"]})}},
        ), patch.object(harness.time, "sleep"):
            result = self.kie.run("key", "minimax-h3/image-to-video", {"prompt": "x"}, timeout=900, task=task)
        self.assertEqual("https://k/c.mp4", self.kie.video_url(result))
        self.assertEqual(("t1", 0.2, True), (task["task_id"], task["usd"], task["ok"]))

    def test_kie_errors_come_as_http_200_with_a_body_code(self):
        with self._replies({"code": 402, "msg": "Insufficient credits"}), self.assertRaisesRegex(RuntimeError, "402"):
            self.kie.run("key", "m", {}, timeout=900)
        with self._replies({"code": 429, "msg": "slow down"}, {"code": 200, "data": {"taskId": "t2"}},
                           {"code": 200, "data": {"state": "success", "creditsConsumed": 1, "resultJson": "{}"}}), patch.object(harness.time, "sleep"):
            self.kie.run("key", "m", {}, timeout=900)
        task = harness.new_task(5)
        with self._replies({"code": 200, "data": {"taskId": "t3"}},
                           {"code": 200, "data": {"state": "fail", "failCode": "500", "failMsg": "Content flagged as sensitive", "creditsConsumed": 0}}), \
                self.assertRaisesRegex(harness.Refused, "kie_fail:500"):
            self.kie.run("key", "m", {}, timeout=900, task=task)
        self.assertEqual(("t3", 0.0, False), (task["task_id"], task["usd"], task["ok"]))
        with self._replies({"code": 200, "data": {"taskId": "t4"}}, {"code": 200, "data": {"state": "fail", "failCode": "500", "failMsg": "internal"}}), \
                self.assertRaises(RuntimeError):
            self.kie.run("key", "m", {}, timeout=900)

    def test_create_is_never_resubmitted_when_kie_may_have_accepted_it(self):
        for reply in ({"code": 500, "msg": "server error"}, {"code": 501, "msg": "failed"}):
            with self._replies(reply) as fetch, self.assertRaises(RuntimeError):
                self.kie.run("key", "m", {}, timeout=900)
            self.assertEqual(1, fetch.call_count, reply)
        with patch.object(harness, "_fetch", side_effect=OSError("reset")) as fetch, patch.object(harness.time, "sleep"), self.assertRaises(OSError):
            self.kie.run("key", "m", {}, timeout=900)
        self.assertEqual(1, fetch.call_count, "a network error around create is not retried")
        with self._replies({"code": 455, "msg": "maintenance"}, {"code": 200, "data": {"taskId": "t5"}},
                           {"code": 200, "data": {"state": "success", "creditsConsumed": 1, "resultJson": "{}"}}) as fetch, patch.object(harness.time, "sleep"):
            self.kie.run("key", "m", {}, timeout=900)
        self.assertEqual(3, fetch.call_count, "455 means Kie did not accept it: create again")


class HostRowTests(unittest.TestCase):
    FAL = {"model": "MiniMax H3", "host": "fal", "endpoint": "minimax/h3/image-to-video", "excluded": False, "score": 1.0}
    KIE = {"model": "MiniMax H3", "host": "kie", "endpoint": "minimax-h3/image-to-video", "excluded": False, "score": 1.0}

    def test_one_model_on_two_hosts_is_two_rows(self):
        results = harness.merge({"models": []}, [self.FAL, self.KIE])
        self.assertEqual(2, len(results["models"]))
        self.assertEqual({"MiniMax H3"}, {r["model"] for r in results["models"]})
        self.assertEqual({"minimax/h3/image-to-video", "kie:minimax-h3/image-to-video"}, {harness.row_key(r) for r in results["models"]})
        found = [{"endpoint": "minimax/h3/image-to-video", "arena_rank": 3}, {"endpoint": "minimax-h3/image-to-video", "host": "kie", "arena_rank": 3}]
        self.assertEqual(["fal", "kie"], [r["host"] for r in harness.passers(results, found)])

    def test_a_row_says_its_host(self):
        self.assertEqual("fal", harness.summarize("e", "M", [_clip()], None)["host"])
        self.assertEqual("kie", harness.summarize("e", "M", [_clip()], None, host="kie")["host"])

    def test_the_workflow_hands_the_kie_key_to_scoring_and_renewal(self):
        workflow = (ROOT / ".github/workflows/stylised-clip-board.yml").read_text()
        self.assertEqual(2, workflow.count("KIE_API_KEY: ${{ secrets.KIE_API_KEY }}"))


if __name__ == "__main__":
    unittest.main()

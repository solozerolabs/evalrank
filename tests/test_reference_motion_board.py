"""The reference-motion board harness: matching, request, jumps, panel, stop rules, journal, items."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "reference-motion"
_SPEC = importlib.util.spec_from_file_location("reference_motion_harness", BOARD / "harness.py")
harness = importlib.util.module_from_spec(_SPEC)
sys.modules["reference_motion_harness"] = harness
_SPEC.loader.exec_module(harness)
clip = harness.clip

PROPS = {
    "prompt": {"type": "string"}, "image_urls": {"type": "array"}, "video_urls": {"type": "array"},
    "aspect_ratio": {"enum": ["auto", "16:9", "9:16"]}, "resolution": {"enum": ["720p", "1080p"]},
    "duration": {"type": "string", "enum": ["auto", "4", "5", "6"]}, "generate_audio": {"type": "boolean"},
}
RECEIPT = {"request_id": "r1", "status_url": "https://q/status", "response_url": "https://q/response"}


def http_error(code: int, body: dict | None = None, url: str = "https://q") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(json.dumps(body or {}).encode()))


def ep(endpoint: str, name: str = "") -> dict:
    return {"endpoint": endpoint, "name": name}


def judged(*faults: int, **changes) -> dict:
    """``check_clip``'s answer when the judges at ``faults`` see a broken clip."""
    answers = [{"judge": j, "answer": {"action": "followed", "subject": "kept", "intact": "broken" if n in faults else "intact"}} for n, j in enumerate(harness.JUDGES)]
    return {"format": True, "no_cut": True, "action": True, "subject": True, "intact": not faults, "quality": 4, "probe": {"seconds": 5.04}, "judge_answers": answers, **changes}


def setUpModule():
    """Every model is the newest of its line here; ``test_newest.py`` checks that rule."""
    stand_in = patch.object(harness.clip.newest, "only", side_effect=lambda found, *, key: list(found))
    stand_in.start()
    unittest.addModuleCleanup(stand_in.stop)


class MatchTests(unittest.TestCase):
    def same(self, name, organization, endpoint, shown=""):
        return harness.same_model(name, organization, ep(endpoint, shown))

    def test_the_exact_model_joins(self):
        for args in (
            ("Dreamina Seedance 2.6 (720p)", "bytedance", "bytedance/seedance-2.6/reference-to-video"),
            ("Wan 3.0", "alibaba", "alibaba/wan-3.0/reference-to-video"),
            ("Wan 2.7", "alibaba", "fal-ai/wan/v2.7/reference-to-video"),
            ("Gemini Omni 1.2 Flash", "google", "google/gemini-omni-flash/v1.2/reference-to-video"),
            ("kling-4.0-20261103", "kling", "kling/v4/reference-to-video"),
            ("MiniMax H3", "minimax", "minimax/h3/reference-to-video"),
            ("Veo 3.1 (Audio)", "google", "fal-ai/veo3.1/reference-to-video"),
            ("Kling 3.0 Pro", "kling", "fal-ai/kling-video/v3/pro/motion-control"),
            ("Kling O1 Pro", "kling", "fal-ai/kling-video/o1/reference-to-video", "Kling O1 Reference Image to Video [Pro]"),
            ("HappyHorse 1.0", "aorizon", "alibaba/happy-horse/reference-to-video"),
        ):
            self.assertTrue(self.same(*args), args)

    def test_another_tier_version_or_brand_never_joins(self):
        for args in (
            ("Dreamina Seedance 2.6 (720p)", "bytedance", "bytedance/seedance-2.6/flash/reference-to-video"),
            ("Dreamina Seedance 2.6 (Fast)", "bytedance", "bytedance/seedance-2.6/reference-to-video"),
            ("Dreamina Seedance 2.5", "bytedance", "bytedance/seedance-2.6/reference-to-video"),
            ("Wan 3.0", "alibaba", "alibaba/wan-3.0-prime/reference-to-video"),
            ("Wan 3.0", "alibaba", "alibaba/happy-wan/v3/reference-to-video"),
            ("Gemini Omni Flash", "google", "google/gemini-omni-flash/v1.2/reference-to-video"),
            ("Gemini Omni 1.2", "google", "google/gemini-omni-flash/v1.2/reference-to-video"),
            ("kling-4.0-20261103", "kling", "kling/v4/flash/reference-to-video"),
            ("kling-4.0-20261103", "kling", "kling/v4.5-preview/reference-to-video"),
            ("Kling 3.0 Pro", "kling", "fal-ai/kling-video/v3/standard/motion-control"),
            ("MiniMax H3", "minimax", "minimax/h3-max/reference-to-video"),
            ("FLUX 3 Video (20260811)", "bfl", "blackforestlabs/flux-3.1/reference-to-video"),
            ("HappyHorse 1.0", "aorizon", "alibaba/happy-horse/v1.1/reference-to-video"),
            ("P-Video", "pruna", "p/reference-to-video"),
        ):
            self.assertFalse(self.same(*args), args)

    def match(self, edit, endpoints, aside=None, i2v=(), terms=None, **props):
        rows = lambda names: [{"model_name": n, "organization": "bytedance", "rank": r} for r, n in names]  # noqa: E731
        found = [{**ep(e, e), "listed": day, "terms": (terms or {}).get(e, "ready"), "props": props.get(e.split("/")[0], PROPS), "required": ["prompt"]} for e, day in endpoints.items()]
        return harness.match({"video_edit": rows(edit), "image_to_video": rows(i2v)}, found, aside or {})

    def test_any_endpoint_that_takes_the_request_is_a_candidate_and_rankings_only_set_the_order(self):
        found, _ = self.match(
            [(2, "Seedance 2.5"), (1, "Muse Video 2")],
            {"new/thing/whatever": "2026-12-09", "old/thing/reference-to-video": "2026-10-20", "bytedance/seedance-2.5/reference-to-video": "2026-07-20",
             "meta/muse-video-2/video-to-video": "2026-12-15", "bytedance/seedance-2.0/reference-to-video": "2026-04-01"},
            i2v=[(1, "Seedance 2.5"), (3, "Seedance 2.0")],
        )
        self.assertEqual(["meta/muse-video-2/video-to-video", "bytedance/seedance-2.5/reference-to-video", "bytedance/seedance-2.0/reference-to-video", "new/thing/whatever", "old/thing/reference-to-video"], [c["endpoint"] for c in found])
        self.assertEqual([("video_edit", 1), ("video_edit", 2), ("image_to_video", 3), None, None], [c["arena"] and (c["arena"]["board"], c["arena"]["rank"]) for c in found])
        self.assertEqual("new", found[3]["organization"])

    def test_what_is_set_aside_or_cannot_take_the_request_is_named_with_its_reason(self):
        photo_only = {k: v for k, v in PROPS.items() if k != "video_urls"}
        found, out = self.match(
            [], {"a/2/x": "2026-02-01", "a/1/x": "2026-01-01", "photo/1/x": "2026-01-01", "source/1/x": "2026-01-01"}, {"a/1/x": {"why": "replaced", "by": "a/2/x"}},
            photo=photo_only, source={**photo_only, "video_url": {"type": "string"}},
        )
        self.assertEqual(["a/2/x"], [c["endpoint"] for c in found])
        self.assertEqual({"a/1/x": "replaced: a/2/x", "source/1/x": "no_photo_and_guide_lists"}, {c["endpoint"]: c["why"] for c in out})

    def test_a_model_fal_does_not_mark_ready_is_listed_with_the_reason_and_never_bought(self):
        days = {"a/1/x": "2026-01-01", "b/1/x": "2026-01-02", "c/1/x": "2026-01-03"}
        found, out = self.match([], days, terms={"b/1/x": "pending", "c/1/x": None})
        self.assertEqual(["a/1/x"], [c["endpoint"] for c in found])
        self.assertEqual({"b/1/x": "data_terms: enterprise_status is pending, not ready", "c/1/x": "data_terms: enterprise_status is missing, not ready"}, {c["endpoint"]: c["why"] for c in out})
        with (
            tempfile.TemporaryDirectory() as tmp, patch.dict(harness.os.environ, {"FAL_API_KEY": "k", "OPENROUTER_API_KEY": "k"}),
            patch.object(harness, "candidates", return_value=(found, out)), patch.object(harness, "make") as make,
        ):
            self.assertEqual(2, harness.main(["make", "--results", f"{tmp}/r.json", "--keep-clips", tmp, "--max-usd", "9", "--models", "b/1/x"]))
            self.assertEqual(0, harness.main(["run", "--results", f"{tmp}/r.json", "--max-usd", "9", "--models", "b/1/x"]))
            make.assert_not_called()

    def test_every_recorded_decision_has_a_reason_a_date_and_a_source(self):
        aside = json.loads((BOARD / "set_aside.json").read_text(encoding="utf-8"))["endpoints"]
        for endpoint, row in aside.items():
            self.assertIn(row["why"], {"replaced", "not_tested"}, endpoint)
            self.assertRegex(row["listed"], r"^20\d\d-\d\d-\d\d$")
            self.assertTrue(row["source"].startswith("https://"), endpoint)
            if row["why"] == "replaced":
                self.assertNotIn(aside.get(row["by"], {}).get("why"), {"replaced"}, endpoint)  # by the newest one

    def test_the_catalogue_is_read_page_by_page_with_schemas_and_dates(self):
        doc = {"components": {"schemas": {"XInput": {"properties": {"prompt": {}, "image_urls": {}}, "required": ["prompt"]}}}}
        row = lambda e: {"endpoint_id": e, "metadata": {"display_name": e.upper(), "date": "2026-12-09T11:00:00Z"}, "enterprise_status": "pending"}  # noqa: E731
        pages = {"=image-to-video&": {"models": [row("a")], "has_more": True, "next_cursor": "2"}, "cursor=2": {"models": [row("c")], "has_more": False}, "=video-to-video&": {"models": [row("b"), row("gone")], "has_more": False}}

        def fetch(code):
            def one(url, **_):
                if url.startswith(clip.FAL_OPENAPI):
                    if url.endswith("gone"):
                        raise http_error(code)
                    return json.dumps(doc).encode()
                return json.dumps(next((page for part, page in reversed(pages.items()) if part in url), {"models": [], "has_more": False})).encode()
            return one

        with patch.object(clip, "_fetch", side_effect=fetch(404)):
            got = harness.catalogue()
        self.assertEqual([("a", "2026-12-09"), ("c", "2026-12-09"), ("b", "2026-12-09")], [(r["endpoint"], r["listed"]) for r in got])
        self.assertEqual((["prompt", "image_urls"], ["prompt"], "pending"), (list(got[0]["props"]), got[0]["required"], got[0]["terms"]))
        with patch.object(clip, "_fetch", side_effect=fetch(500)), patch.object(clip.time, "sleep"), self.assertRaises(urllib.error.HTTPError):
            harness.catalogue()  # trouble never drops a model in silence

    def test_a_schema_that_cannot_take_the_job_is_left_out_with_its_reason(self):
        for change, why in (
            ({"video_urls": None}, "no_photo_and_guide_lists"), ({"resolution": {"enum": ["480P", "2K", "4K"]}}, "no_resolution_720p_to_1080p"),
            ({"aspect_ratio": {"enum": ["16:9"]}}, "no_aspect_ratio_9:16"), ({"duration": {"type": "integer", "minimum": 8}}, "no_duration_5"),
            ({"duration": None}, "no_duration"),
        ):
            props = {k: v for k, v in {**PROPS, **change}.items() if v is not None}
            self.assertEqual(why, harness.left_out(props, ["prompt"]))
        self.assertEqual("needs_loras", harness.left_out(PROPS, ["prompt", "loras"]))
        self.assertIsNone(harness.left_out(PROPS, ["prompt"]))


class RequestTests(unittest.TestCase):
    def body(self, props):
        return harness.reference_inputs(props, image="I", guide="G", seconds=5, aspect="9:16", direction="She waves.")

    def test_the_request_names_what_each_reference_is_for_and_is_silent(self):
        body = self.body(PROPS)
        self.assertEqual((["I"], ["G"], "9:16", "720p", "5", False), tuple(body[k] for k in ("image_urls", "video_urls", "aspect_ratio", "resolution", "duration", "generate_audio")))
        self.assertTrue(body["prompt"].startswith("Take the subject, clothes, product and setting from every reference image."))
        self.assertTrue(body["prompt"].endswith("\n\nShe waves."))

    def test_a_nullable_shape_and_every_pair_of_reference_lists_work(self):
        props = {**PROPS, "reference_image_urls": {}, "aspect_ratio": {"anyOf": [{"enum": ["16:9", "9:16"]}, {"type": "null"}]}}
        del props["image_urls"]
        body = self.body(props)
        self.assertEqual((["I"], ["G"], "9:16"), (body["reference_image_urls"], body["video_urls"], body["aspect_ratio"]))

    def test_named_references_are_called_by_name_in_the_prompt(self):
        props = {k: v for k, v in PROPS.items() if k not in {"image_urls", "video_urls"}} | {"image_references": {}, "video_references": {}}
        body = self.body(props)
        self.assertEqual(([{"ref_name": "photo", "image_url": "I"}], [{"ref_name": "guide", "video_url": "G"}]), (body["image_references"], body["video_references"]))
        self.assertIn("from @photo.", body["prompt"])
        self.assertIn("from @guide,", body["prompt"])
        self.assertNotIn("reference", body["prompt"])

    def test_a_model_of_one_size_is_sent_no_size(self):
        doc = {"components": {"schemas": {"XInput": {"properties": {k: v for k, v in PROPS.items() if k != "resolution"}, "required": []}}}}
        with patch.object(clip, "_fetch", return_value=json.dumps(doc).encode()):
            props, _ = harness.model_inputs("sand-ai/magi-2/reference-to-video")
            other, _ = harness.model_inputs("other/model")
        self.assertEqual("1080p", harness.pick_resolution(props))
        self.assertNotIn("resolution", self.body(props))
        self.assertNotIn("resolution", other)

    def test_the_resolution_is_720p_or_the_next_size_up_to_1080(self):
        for enum, want in ((["480p", "720p", "1080p"], "720p"), (["480P", "768P", "2K", "4K"], "768P"), (["1080p", "768p"], "768p"), (["1080p", "4k"], "1080p")):
            self.assertEqual(want, self.body({**PROPS, "resolution": {"enum": enum}})["resolution"])
        for enum in (["480p", "540p"], ["1440p", "2k"], ["auto"], []):
            with self.assertRaises(harness.Refused):
                self.body({**PROPS, "resolution": {"enum": enum}})

    def test_a_short_prompt_cap_gets_the_direction_alone_and_mixed_keys_work(self):
        props = {**PROPS, "prompt": {"maxLength": 50}, "reference_video_urls": {}, "duration": {"anyOf": [{"type": "integer", "minimum": 2}, {"type": "null"}]}}
        del props["video_urls"]
        body = self.body(props)
        self.assertEqual(("She waves.", ["G"], 5), (body["prompt"], body["reference_video_urls"], body["duration"]))


class CheckTests(unittest.TestCase):
    def test_a_one_frame_jump_in_part_of_the_picture_is_found_and_motion_is_not(self):
        size = 100
        jump = [bytes([200] * 15 + [90] * 85)] * 8 + [bytes([40] * 15 + [90] * 85)] * 8
        self.assertEqual([0.15], [a for a in harness.jump_areas(jump) if a])
        slide = [bytes([(i * 30 + p) % 256 for p in range(size)]) for i in range(8)]  # every frame changes as much
        self.assertEqual(0, max(harness.jump_areas(slide)[2:5]))

    def test_a_jump_the_guide_has_too_is_excused(self):
        steps = {"clip": ((1.0, 0.2), (3.0, 0.2)), "guide": ((1.2, 0.05),), "still": ((1.2, 0.01),)}
        with patch.object(harness, "measure_jumps", side_effect=lambda p: steps[p]):
            self.assertEqual([3.0], harness.jumps("clip", "guide"))
            self.assertEqual([1.0, 3.0], harness.jumps("clip", "still"))

    def test_format_is_shape_length_and_no_audio(self):
        good = {"width": 720, "height": 1280, "audio": False, "seconds": 5.04}
        self.assertTrue(harness.format_ok(good, "9:16", 5))
        self.assertTrue(harness.format_ok({**good, "width": 704}, "9:16", 5))
        for change in ({"audio": True}, {"seconds": 4.5}, {"seconds": 6}, {"width": 1280, "height": 720}, {"width": 0}):
            self.assertFalse(harness.format_ok({**good, **change}, "9:16", 5), change)

    def test_one_judge_fails_a_check_and_a_missing_answer_decides_nothing(self):
        good = {"action": "followed", "subject": "kept", "intact": "intact", "quality": 5}
        bad = {**good, "intact": "broken", "quality": 2}
        self.assertEqual({"action": True, "subject": True, "intact": False, "quality": 5}, harness.panel([good, bad, good]))
        self.assertEqual({"action": True, "subject": True, "intact": True, "quality": 5}, harness.panel([good, good, good]))
        for short in ([good, None, good], [good, None, bad], [None, None, None]):
            got = harness.panel(short)
            self.assertEqual({None}, set(got.values()))
            self.assertEqual((False, True), harness.verdict({"format": True, "no_cut": True, **got}))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_real_files_reach_every_judge_as_labelled_frames(self):
        item = next(i for i in harness.items()["items"] if i["id"] == "checklist")
        guide, asked = BOARD / item["guide"]["file"], []
        answer = {"timeline": "", "action": "followed", "subject": "kept", "intact": "intact", "quality": 4, "notes": ""}

        def fetch(_, *, headers, data):
            asked.append(json.loads(data)["messages"][0]["content"])
            return json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}], "usage": {"cost": 0.05}}).encode()

        journal = harness.Journal(None, max_usd=1)
        with patch.object(clip, "_fetch", side_effect=fetch):  # the guide itself stands in for the made clip
            got = harness.check_clip(guide, item, BOARD / item["still"]["file"], guide, 5, journal=journal, api_key="k")
        self.assertEqual((True, False), harness.verdict(got))
        self.assertEqual([1 + harness.GUIDE_SHOTS + 5 * harness.FPS] * 3, [sum(p["type"] == "image_url" for p in content) for content in asked])
        self.assertEqual("CLIP t=4.88s", asked[0][-2]["text"])
        self.assertAlmostEqual(0.15, journal.committed())  # the bill replaces the reserve

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_one_judge_fails_a_clip_and_nobody_is_asked_again(self):
        item = next(i for i in harness.items()["items"] if i["id"] == "checklist")
        guide = BOARD / item["guide"]["file"]

        def check(*changes):
            asked = []

            def fetch(_, *, headers, data):
                asked.append(model := json.loads(data)["model"])
                change = changes[harness.JUDGES.index(model)]
                answer = {"timeline": "", "action": "followed", "subject": "kept", "intact": "intact", "quality": 4, "notes": ""}
                return json.dumps({"choices": [{"message": {"content": "" if change is None else json.dumps({**answer, **change})}}], "usage": {"cost": 0.01}}).encode()

            with patch.object(clip, "_fetch", side_effect=fetch):
                got = harness.check_clip(guide, item, BOARD / item["still"]["file"], guide, 5, journal=harness.Journal(None, max_usd=5), api_key="k")
            self.assertEqual(sorted(harness.JUDGES), sorted(asked))
            self.assertEqual(list(harness.JUDGES), [a["judge"] for a in got["judge_answers"]])
            return got

        got = check({}, {}, {"subject": "changed"})
        self.assertEqual(((False, False), True, False, True), (harness.verdict(got), got["action"], got["subject"], got["intact"]))
        for changes in (({}, None, {}), ({"intact": "broken"}, None, {})):  # a missing answer decides nothing
            got = check(*changes)
            self.assertEqual(((False, True), None), (harness.verdict(got), got["intact"]))

    def test_one_failed_check_decides_even_when_the_panel_could_not(self):
        checks = {"format": True, "no_cut": True, "action": True, "subject": True, "intact": True}
        self.assertEqual((True, False), harness.verdict(checks))
        self.assertEqual((False, False), harness.verdict({**checks, "no_cut": False, "intact": None}))
        self.assertEqual((False, True), harness.verdict({**checks, "intact": None}))


class StopTests(unittest.TestCase):
    ITEMS = [{"id": str(i)} for i in range(8)]

    def play(self, results):
        return harness.play_model(self.ITEMS, lambda item: {"passed": results[int(item["id"])] == "p", "error": results[int(item["id"])] == "e"})

    def test_a_model_stops_at_its_second_fail(self):
        clips, stopped = self.play("ffpppppp")
        self.assertEqual((2, True), (len(clips), stopped))
        clips, stopped = self.play("pepfpppp")
        self.assertEqual((8, False), (len(clips), stopped))

    def in_flight(self, fails):
        """How many clips run together at each clip's start, when the clips in ``fails`` fail."""
        running, seen, lock = 0, {}, threading.Lock()

        def one(item):
            nonlocal running
            with lock:
                running += 1
                seen[int(item["id"])] = running
            threading.Event().wait(0.02)
            with lock:
                running -= 1
            return {"passed": item["id"] not in fails, "error": False}

        harness.play_model(self.ITEMS, one)
        return seen

    def test_the_two_hardest_clips_go_one_at_a_time_then_two_together_until_a_fail(self):
        seen = self.in_flight("")
        self.assertEqual(([1, 1], 2), ([seen[0], seen[1]], max(seen.values())))
        self.assertEqual({1}, set(self.in_flight("0").values()))
        self.assertEqual({0, 1}, set(self.in_flight("01")))  # a weak model costs two clips

    def rows(self, *names):
        return [{"endpoint": n, "excluded": False, "pass_rate": 1.0, "score": 0.8} for n in names]

    FOUND = [
        {"endpoint": "a", "organization": "bytedance"}, {"endpoint": "b", "organization": "bytedance"}, {"endpoint": "c", "organization": "alibaba"},
        {"endpoint": "d", "organization": "google"}, {"endpoint": "e", "organization": "kling"}, {"endpoint": "f", "organization": "google"},
    ]

    def test_after_two_makers_only_the_us_and_eu_list_is_tried_until_one_passes(self):
        outcome = dict.fromkeys("abcdef", "p")
        self.assertEqual(["a", "c", "d"], self.round([], outcome))  # b is a's sibling; d ends it
        self.assertEqual(["a", "c", "d", "f"], self.round([], outcome | {"d": "f"}))  # never e
        self.assertEqual(["a", "b", "c", "d", "e"], self.round([], outcome | {"a": "f", "b": "f", "c": "f"}))  # d is on the list: two are enough

    def test_a_failed_models_siblings_stay_and_a_better_ranked_newcomer_is_tried(self):
        outcome = dict.fromkeys("abcdef", "p")
        self.assertEqual(["a", "b", "c", "d"], self.round([], outcome | {"a": "f"}))
        self.assertEqual(["a"], self.round(self.rows("c", "d"), outcome))

    def round(self, models, outcome, **options):
        journal, played = harness.Journal(None, max_usd=1), []
        journal.begin()
        results = {"models": models}

        def score(candidate):
            played.append(candidate["endpoint"])
            return {**self.rows(candidate["endpoint"])[0], "passed": 8, "clips": 8, "stopped": outcome[candidate["endpoint"]] == "f", "excluded": outcome[candidate["endpoint"]] == "f"}

        with tempfile.TemporaryDirectory() as tmp:
            harness.score_round(results, self.FOUND, Path(tmp) / "r.json", journal, score, **{"wanted": set(), "rescore": False, "max_models": 0, **options})
        return played

    def test_the_round_stops_and_a_stopped_model_is_never_tried_again(self):
        outcome = dict.fromkeys("abcdef", "p")
        stopped = {"endpoint": "a", "excluded": True, "stopped": True, "pass_rate": 0.0, "score": 0}
        errored = {"endpoint": "b", "excluded": True, "stopped": False, "pass_rate": 0.0, "score": 0, "attempts": 1}
        self.assertEqual(["b"], self.round([stopped, errored], outcome, max_models=1))
        self.assertEqual(["c"], self.round([stopped, {**errored, "attempts": 3}], outcome, max_models=1))
        self.assertEqual(["e"], self.round(self.rows("a", "d"), outcome, wanted={"e"}))

    def test_a_price_renews_at_twenty_days(self):
        now = datetime(2027, 1, 30, tzinfo=UTC)
        row = lambda days: {**self.rows("a")[0], "billing": {"billed_at": (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"), "tasks": [{"task_id": "t", "ok": True}]}}  # noqa: E731
        self.assertEqual([0, 1], [len(harness.due_for_price({"models": [row(d)]}, self.FOUND, now=now)) for d in (19, 20)])


class JournalTests(unittest.TestCase):
    """``make`` against a fake fal: what is sent, counted and never sent twice."""

    def setUp(self):
        self.sent = 0
        for target, name, value in ((clip, "POLL_SECONDS", 0), (clip.time, "sleep", lambda _: None)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def fal(self, *, submit=None, status=None, response=None):
        def fetch(url, **_):
            answer = {RECEIPT["status_url"]: status or {"status": "COMPLETED"}, RECEIPT["response_url"]: response or {"video": {"url": "https://v/1.mp4"}}}.get(url)
            if answer is None:
                self.sent += 1
                answer = submit or RECEIPT
            if isinstance(answer, Exception):
                raise answer
            return json.dumps(answer).encode()
        return patch.object(clip, "_fetch", side_effect=fetch)

    def make(self, journal):
        return harness.make(journal, "e::x", "e", {"prompt": "p"}, 2.0, seconds=5, fal_key="k")

    def journal(self, **options):
        journal = harness.Journal(None, **{"max_usd": 10, **options})
        journal.begin()
        return journal

    def test_a_made_clip_is_read_back_not_made_again(self):
        journal = self.journal()
        with self.fal():
            first = self.make(journal)
            self.assertEqual(first, self.make(journal))
        self.assertEqual((1, 2.0, "https://v/1.mp4"), (self.sent, journal.committed(), first["url"]))
        self.assertTrue(journal.job("e::x")["tasks"][0]["ok"])

    def test_the_limit_stops_before_the_job_is_sent(self):
        journal = self.journal(max_usd=1.99)
        with self.fal(), self.assertRaises(harness.RunStop):
            self.make(journal)
        self.assertEqual(0, self.sent)

    def test_an_unknown_job_counts_and_is_never_sent_again_by_itself(self):
        for trouble in (TimeoutError(), http_error(500), ConnectionResetError()):
            self.sent, journal = 0, self.journal()
            with self.fal(submit=trouble):
                self.assertTrue(self.make(journal)["error"])
                self.assertEqual("unknown_job", self.make(journal)["code"])
            self.assertEqual((1, 2.0), (self.sent, journal.committed()), trouble)
        journal.end()
        journal.begin()
        self.assertEqual(2.0, journal.committed())  # still counted in the next round
        journal.resend_unknown = True
        with self.fal():
            self.assertIn("url", self.make(journal))

    def test_an_accepted_job_is_polled_after_a_lost_connection(self):
        journal = self.journal()
        with self.fal(status=ConnectionResetError()):
            self.assertTrue(self.make(journal)["error"])
        self.assertEqual("accepted", journal.job("e::x")["status"])
        with self.fal():
            made = self.make(journal)
        self.assertEqual((1, 2.0), (self.sent, journal.committed()))
        self.assertNotIn("seconds_to_video", made)  # the wait across two runs is not the model's

    def test_a_failure_fal_reports_is_an_error_tried_again_and_not_counted(self):
        journal = self.journal()
        with self.fal(status={"status": "COMPLETED", "error": "worker died"}, response=http_error(500)):
            out = self.make(journal)
        self.assertEqual((True, harness.TRIES, 0.0), (out["error"], self.sent, journal.committed()))
        self.assertEqual([False] * harness.TRIES, [t["ok"] for t in journal.job("e::x")["tasks"]])

    OUTAGE = {"detail": [{"type": "downstream_service_unavailable", "loc": ["body"], "msg": "x"}]}

    def outage(self):
        return self.fal(response=http_error(504, self.OUTAGE))

    def test_a_provider_outage_is_final_for_its_request_and_sends_two_at_most(self):
        journal = self.journal()
        with self.outage():
            out = self.make(journal)
        self.assertEqual((harness.NOT_MADE, True, 2, 0.0, "over"), (out["code"], out["error"], self.sent, journal.committed(), journal.job("e::x")["status"]))
        with self.fal():  # a later run sends a new one
            self.assertIn("url", self.make(journal))
        self.assertEqual((3, 2.0), (self.sent, journal.committed()))

    def test_an_outage_left_accepted_by_an_earlier_run_is_followed_by_two_new_requests(self):
        journal = self.journal()
        with self.fal(status=ConnectionResetError()):
            self.make(journal)
        self.sent = 0
        with self.outage():
            self.assertEqual(harness.NOT_MADE, self.make(journal)["code"])
        self.assertEqual((2, 0.0), (self.sent, journal.committed()))

    def test_a_server_error_fal_does_not_confirm_is_never_sent_again(self):
        journal = self.journal()
        with self.fal(response=http_error(500)):
            self.assertTrue(self.make(journal)["error"])
        self.assertEqual((1, 2.0, "accepted"), (self.sent, journal.committed(), journal.job("e::x")["status"]))

    def test_a_refusal_is_the_models_fail_and_our_own_bad_field_is_not(self):
        for detail, error in (
            ({"type": "content_policy_violation"}, False), ({"type": "value_error", "loc": ["body", "video_urls", 0]}, False),
            ({"type": "value_error", "loc": ["body", "duration"]}, True),
        ):
            journal = self.journal()
            with self.fal(submit=http_error(422, {"detail": [detail]})):
                self.assertEqual(error, self.make(journal)["error"], detail)
            self.assertEqual(0.0, journal.committed())

    def test_a_refused_key_stops_the_run(self):
        with self.fal(submit=http_error(403)), self.assertRaises(harness.RunStop) as stop:
            self.make(self.journal())
        self.assertEqual(4, stop.exception.code)

    def test_a_killed_run_resumes_its_spend_and_clips_from_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            first = harness.Journal(path, max_usd=10, identity="i")
            first.begin()
            with self.fal():
                self.make(first)
            again = harness.Journal(path, max_usd=10, identity="i")  # never reached end()
            again.begin()
            self.assertEqual((2.0, "made"), (again.committed(), again.job("e::x")["status"]))
            again.end()
            third = harness.Journal(path, max_usd=10, identity="i")
            third.begin()
            self.assertEqual(0.0, third.committed())
            third.state["scored"] = ["e"]
            third.update("e::x", clip={"passed": True})
            other = harness.Journal(path, max_usd=10, identity="other")  # new judges: the paid clip stays, its verdict goes
            self.assertEqual(([], "https://v/1.mp4", None), (other.state["scored"], other.job("e::x")["made"]["url"], other.job("e::x").get("clip")))

    def test_only_a_changed_item_asks_for_a_new_clip(self):
        first, second = harness.items()["items"][:2]
        key = harness.clip_key("e", first)
        self.assertEqual(key, harness.clip_key("e", dict(first)))
        self.assertNotEqual(key, harness.clip_key("e", {**first, "direction": "another"}))
        self.assertTrue(harness.clip_key("e", second).startswith(f"e::{second['id']}::"))

    def test_the_published_price_is_the_normal_one_not_the_discounted_one(self):
        flux = {"model": "F", "endpoint": "blackforestlabs/flux-3.1/reference-to-video", "arena": None}
        row = harness.summarize(flux, [], False, {"unit": "seconds", "unit_price": 0.0975}, "720p")
        self.assertEqual(0.13, row["usd_per_second"])  # fal's live price that day had 25% off
        self.assertIsNone(harness.summarize({**flux, "endpoint": "new/model"}, [], False, {"unit": "seconds", "unit_price": 0.1}, "720p")["usd_per_second"])
        for endpoint, price in json.loads(harness.NORMAL_PRICES.read_text(encoding="utf-8"))["endpoints"].items():
            self.assertGreater(price["usd_per_second"], 0, endpoint)
            self.assertEqual(f"https://fal.ai/models/{endpoint}", price["source"])
        self.assertEqual((0.12, 0.224), tuple(harness.normal_price(e) for e in ("minimax/h3/reference-to-video", "alibaba/happy-wan/prime/reference-to-video")))

    def test_the_reserve_is_above_the_listed_price(self):
        self.assertEqual(2.0, harness.reserve_usd({"unit": "seconds", "unit_price": 0.1}, 5, "720p"))  # 5 s in and out, doubled
        self.assertEqual(5.05, harness.reserve_usd({"unit": "1000 tokens", "unit_price": 0.0234}, 5, "720p"))
        for price in (None, {"unit": "videos", "unit_price": 1}, {"unit": "tokens", "unit_price": 1}):
            self.assertEqual(harness.UNKNOWN_UNIT_USD, harness.reserve_usd(price, 5, "768P"))


class EyeTests(unittest.TestCase):
    CLIP = {"clip_sha256": "s", "passed": True, "error": False, "code": None}

    def test_a_clip_counts_only_when_the_panel_and_the_eye_pass_it(self):
        for panel, eye, want in ((True, True, True), (True, False, False), (False, True, False), (False, False, False)):
            got = harness.with_eye({**self.CLIP, "passed": panel}, {"s": {"eye": eye}})
            self.assertEqual((want, panel, eye, False), (got["passed"], got["panel_passed"], got["eye_passed"], got["error"]))

    def test_a_clip_nobody_checked_is_undecided_and_a_panel_fail_stays_a_fail(self):
        got = harness.with_eye(self.CLIP, {})
        self.assertEqual((False, True, True, None, "eye_missing"), tuple(got[k] for k in ("passed", "error", "panel_passed", "eye_passed", "code")))
        self.assertFalse(harness.with_eye({**self.CLIP, "passed": False}, {})["error"])
        self.assertIsNone(harness.with_eye({**self.CLIP, "passed": False, "error": True}, {})["panel_passed"])

    def test_an_eye_fail_after_a_panel_pass_gets_no_retake(self):
        self.assertFalse(harness.retake_due({**judged(), "error": False, "delivered": True}))  # the eye is not asked

    def test_the_published_agreement_is_counted_from_the_recorded_verdicts(self):
        got = harness.eye_agreement()
        self.assertEqual(0, got["critical_clips_passed"])
        self.assertEqual(got["all"]["clips"], sum(c["clips"] for c in got["by_case"].values()))
        self.assertGreaterEqual(got["all"]["clips"], 49)
        for sha, row in harness.eye_verdicts().items():
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
            self.assertIn(row["eye"], (True, False))
            self.assertIn(row["panel"], (True, False, None))  # None: not judged yet


class RowTests(unittest.TestCase):
    def setUp(self):
        class Everyone(dict):
            def get(self, *_):
                return {"eye": True}
        patcher = patch.object(harness, "eye_verdicts", return_value=Everyone())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_model_is_made_judged_and_written_as_the_contract_row(self):
        candidate = {"model": "M 1", "endpoint": "m/1/reference-to-video", "organization": "m", "arena": {"board": "video_edit", "name": "M 1", "rank": 3}}
        made = {"url": "https://v/1.mp4", "seconds_to_video": 60.0}
        journal = harness.Journal(None, max_usd=1)

        def make(journal, key, *_, **__):
            journal.state["jobs"][key] = {"status": "made", "tasks": [{"task_id": key, "usd": None, "seconds": 5, "wall_s": 9, "ok": True}]}
            return made

        def check(raw, item, *_, **__):
            return judged(0, 1) if item["id"] == "stirring" else judged()

        with (
            patch.object(harness, "model_inputs", return_value=(PROPS, [])), patch.object(clip, "list_price", return_value=None),
            patch.object(harness, "make", side_effect=make), patch.object(harness, "check_clip", side_effect=check), patch.object(clip, "_fetch", return_value=b"mp4"),
        ):
            urls = {part["file"]: "u" for i in harness.items()["items"] for part in (i["still"], i["guide"])}
            row = harness.score_model(candidate, urls, journal=journal, fal_key="k", api_key="k", keep=None)
        self.assertEqual((8, 7, 0, False, "passed", False, 0.875, 0.7), tuple(row[k] for k in ("clips", "passed", "errors", "stopped", "status", "excluded", "pass_rate", "score")))
        self.assertEqual((8, 5.04, "720p"), (len(row["billing"]["tasks"]), row["billing"]["tasks"][0]["seconds"], row["resolution"]))
        check_row(self, row)

    def retaken(self, first, second):
        """``play`` on one case whose two clips get these checks: ``(result, journal, clips made)``."""
        item, made, checks = harness.items()["items"][0], [], [first, second]
        journal = harness.Journal(None, max_usd=1)

        def make(journal, key, *_, **__):
            made.append(key)
            job = journal.state["jobs"].setdefault(key, {"tasks": [{"task_id": key, "seconds": 5}]})
            return job.setdefault("made", {"url": "https://v/1.mp4"})

        def play():
            with patch.object(harness, "make", side_effect=make), patch.object(harness, "check_clip", side_effect=lambda *_, **__: checks.pop(0)), patch.object(clip, "_fetch", return_value=b"mp4"):
                urls = {part["file"]: "u" for part in (item["still"], item["guide"])}
                return harness.play({"endpoint": "e"}, item, PROPS, urls, 1.0, journal=journal, fal_key="k", api_key="k", keep=None)
        return play(), journal, made, play, checks

    def test_one_judges_fail_is_made_again_once_and_the_second_clip_decides(self):
        for second, passed in ((judged(), True), (judged(1), False), (judged(0, 1, 2), False), (judged(format=False), False)):
            out, journal, made, play, _ = self.retaken(judged(2), second)
            self.assertEqual((passed, False, 2), (out["passed"], out["error"], len(made)))
            self.assertEqual((False, made[0] + harness.RETAKE), (out["first_take"]["passed"], made[1]))
            self.assertEqual(3, len(out["first_take"]["judge_answers"]))
            self.assertEqual([1, 1], [len(journal.job(key)["tasks"]) for key in made])  # both bills
            self.assertEqual(out, play())
            self.assertEqual(2, len(made))

    def test_no_retake_after_a_pass_two_judges_a_measured_fault_or_a_missing_answer(self):
        unanswered = judged(0, action=None, subject=None, intact=None)
        unanswered["judge_answers"][1]["answer"] = None
        for first in (judged(), judged(0, 1), judged(0, format=False), judged(0, no_cut=False), unanswered):
            out, _, made, _, left = self.retaken(first, judged())
            self.assertEqual((1, 1), (len(made), len(left)))
            self.assertNotIn("first_take", out)

    def test_an_undecided_second_clip_is_judged_again_later_and_the_first_is_not(self):
        missing = judged(action=None, subject=None, intact=None)
        out, journal, made, play, checks = self.retaken(judged(2), missing)
        self.assertEqual((True, None), (out["error"], journal.job(made[0]).get("clip")))
        checks.append(judged())
        self.assertTrue(play()["passed"])
        self.assertEqual([made[0], made[0] + harness.RETAKE, made[0] + harness.RETAKE], made)

    def test_an_unfinished_model_is_undecided(self):
        base = {"delivered": True, "code": None, "quality": 4}
        ok, lost, bad = {**base, "passed": True, "error": False}, {**base, "passed": False, "error": True}, {**base, "passed": False, "error": False}
        candidate = {"model": "M", "endpoint": "e", "arena": None}
        for clips, stopped, want in (([ok] * 7 + [lost], False, "passed"), ([ok] * 6 + [lost, bad], False, "undecided"), ([ok] * 4, False, "undecided"), ([bad, bad], True, "failed")):
            row = harness.summarize(candidate, clips, stopped, None, "720p")
            self.assertEqual((want, want != "passed"), (row["status"], row["excluded"]))

    def test_an_outage_leaves_the_model_undecided_and_a_refusal_or_bad_format_fails_it(self):
        candidate = {"model": "M", "organization": "v", "arena": {"board": "video_edit", "name": "M", "rank": 1}, "endpoint": "e"}
        ok = {"passed": True, "error": False, "code": None, "delivered": True, "quality": 4}
        lost = {**ok, "passed": False, "error": True, "code": harness.NOT_MADE, "delivered": None}
        refused = {**ok, "passed": False, "delivered": False, "code": "http_422:content_policy_violation", "quality": None}
        bad_format = {**ok, "passed": False, "format": False}

        def score(first, second):
            clips = {"stirring": first, "pouring": second}
            with (
                patch.object(harness, "model_inputs", return_value=(PROPS, [])), patch.object(clip, "list_price", return_value=None),
                patch.object(harness, "play", side_effect=lambda _, item, *__, **___: {"case_id": item["id"], "aspect": item["aspect"], **clips.get(item["id"], ok)}),
            ):
                return harness.score_model(candidate, {}, journal=harness.Journal(None, max_usd=1), fal_key="k", api_key="k", keep=None)

        for second in (ok, bad_format):
            with self.assertRaisesRegex(RuntimeError, "undecided.*stirring"):
                score(lost, second)
        for fail in (refused, bad_format):
            row = score(fail, ok)
            self.assertEqual((7, 0, False), (row["passed"], row["errors"], row["stopped"]))
            self.assertTrue(score(fail, fail)["stopped"])

    def test_make_judges_nothing_and_the_later_run_judges_the_same_clips_without_paying_again(self):
        endpoint = "v/m/reference-to-video"
        candidate = {"model": "M", "organization": "v", "arena": {"board": "video_edit", "name": "M", "rank": 1}, "endpoint": endpoint}
        bad = judged(0, 1)
        urls = {part["file"]: "u" for i in harness.items()["items"] for part in (i["still"], i["guide"])}
        sent = []

        def submit(url, headers, body):
            sent.append(url)
            return json.dumps({"request_id": f"r{len(sent)}", "status_url": "https://q/status", "response_url": "https://q/result"}).encode()

        def fetch(url, **_):
            return {"https://q/status": b'{"status": "COMPLETED"}', "https://q/result": b'{"video": {"url": "https://v/clip.mp4"}}'}.get(url, b"mp4")

        with (
            tempfile.TemporaryDirectory() as tmp, patch.object(harness, "_stylised_submit", side_effect=submit), patch.object(clip, "_fetch", side_effect=fetch) as fetched,
            patch.object(harness, "model_inputs", return_value=(PROPS, [])), patch.object(clip, "list_price", return_value={"unit": "seconds", "unit_price": 0.05}),
            patch.object(harness, "upload_items", return_value=urls), patch.object(harness, "judge") as judge, patch.object(harness, "check_clip", return_value=bad) as check,
        ):
            keep, state = Path(tmp), Path(tmp) / "state.json"
            journal = harness.Journal(state, max_usd=10)
            journal.begin()
            self.assertEqual(0, harness.make_clips([candidate], set(), journal=journal, fal_key="k", keep=keep))
            self.assertEqual((8, 8, 8.0), (len(sent), len(list(keep.glob("*.mp4"))), journal.committed()))  # no stop at a second fail
            self.assertEqual(0, harness.make_clips([candidate], {"stirring"}, journal=journal, fal_key="k", keep=keep, retake=True))
            self.assertEqual((9, 9), (len(sent), len(list(keep.glob("*.mp4")))))  # the second clip stands beside the first
            self.assertEqual(1, harness.make_clips([{**candidate, "endpoint": "other"}], {"stirring"}, journal=journal, fal_key="k", keep=keep, retake=True))
            self.assertEqual(9, len(sent))  # no first clip, no retake
            judge.assert_not_called()
            check.assert_not_called()
            fetched.reset_mock()
            later = harness.Journal(state, max_usd=80)
            later.begin()
            row = harness.score_model(candidate, urls, journal=later, fal_key="k", api_key="k", keep=keep)
            self.assertEqual((9, True, 9.0), (len(sent), row["stopped"], later.committed()))
            fetched.assert_not_called()
            self.assertEqual(keep, check.call_args.args[0].parent)

    def test_answers_are_read_back_and_an_unanswered_call_keeps_its_reserve(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, asked = Path(tmp) / "answers.jsonl", []
            call = lambda verdict, usd: lambda: (asked.append(1), (verdict, usd))[1]  # noqa: E731
            first = harness.Answers(path)
            first.ask(("p1", "clip", "a"), 0.2, call({"quality": 4}, 0.05))
            first.ask(("p1", "clip", "b"), 0.2, call(None, None))
            with self.assertRaises(KeyboardInterrupt):
                first.ask(("p1", "clip", "c"), 0.2, lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
            again = harness.Answers(path)
            self.assertAlmostEqual(0.45, again.usd)
            self.assertEqual(({"quality": 4}, 0.05), again.ask(("p1", "clip", "a"), 0.2, call(None, None)))
            again.ask(("p2", "clip", "a"), 0.2, call({"quality": 2}, 0.05))  # a new prompt is a new try
            self.assertEqual(3, len(asked))
            self.assertAlmostEqual(0.5, again.usd)

    def test_calibrate_reports_misses_and_the_bar(self):
        sample = [{"video": v, "still": "s", "guide": "g", "direction": "d", "aspect": "9:16", "seconds": 5, "passed": ok, "critical": not ok, "labels": {"intact": ok}} for v, ok in (("good", True), ("bad", False))]

        def report(bad_intact):
            got = {"format": True, "no_cut": True, "action": True, "subject": True, "quality": 4, "cuts": [], "judge_answers": [], "judge_usd": 0.1}
            with patch.object(harness, "check_clip", side_effect=lambda v, *_, **__: {**got, "intact": str(v) == "good" or bad_intact}):
                return harness.calibrate(sample, journal=harness.Journal(None, max_usd=1), api_key="k")

        self.assertTrue(report(False)["meets_bar"])
        missed = report(True)
        self.assertEqual((False, ["bad"], ["bad"], 0.5), (missed["meets_bar"], missed["critical_misses"], missed["misses"], missed["agreement"]))
        self.assertEqual({"agree": 1, "disagree": 1, "undecided": 0}, missed["per_check"]["intact"])


def check_row(test: unittest.TestCase, row: dict) -> None:
    clips = row["clip_results"]
    judged = [c for c in clips if not c["error"]]
    test.assertEqual((len(clips), sum(c["passed"] for c in judged), len(clips) - len(judged)), (row["clips"], row["passed"], row["errors"]))
    test.assertEqual(("failed" if row["stopped"] else "passed" if row["passed"] >= 7 else "undecided"), row["status"])
    test.assertEqual(row["status"] != "passed", row["excluded"])
    test.assertEqual(row["stopped"], len(judged) - row["passed"] >= harness.MAX_FAILS)
    test.assertAlmostEqual(sum(c["quality"] / 5 for c in judged if c["passed"]) / max(1, len(judged)), row["score"], places=4)
    test.assertTrue(row["arena"] is None or {"board", "name", "rank"} == set(row["arena"]))
    for c in clips:
        test.assertEqual({*harness.CLIP_FIELDS, "first_take"}, set(c))
        if c["passed"]:
            test.assertTrue(all(c[name] is True for name in harness.CHECKS))


class BoardTests(unittest.TestCase):
    def test_items_are_four_tall_four_wide_pinned_silent_and_small(self):
        spec = harness.items()
        self.assertEqual([4, 4], [sum(i["aspect"] == a for i in spec["items"]) for a in ("9:16", "16:9")])
        self.assertEqual(8, len({i["id"] for i in spec["items"]}))
        self.assertTrue({"pouring", "stirring"} <= {i["id"] for i in spec["items"]})
        files = [part for i in spec["items"] for part in (i["still"], i["guide"])]
        for part in files:
            self.assertEqual(part["sha256"], hashlib.sha256((BOARD / part["file"]).read_bytes()).hexdigest(), part["file"])
        self.assertLess(sum((BOARD / p["file"]).stat().st_size for p in files), 12_000_000)

    def test_the_published_board_matches_the_harness_and_its_clips(self):
        board = json.loads((BOARD / "results.json").read_text(encoding="utf-8"))
        fresh = harness.empty_results()
        for key in ("object", "metric", "datasets", *harness.IDENTITY):
            self.assertEqual(fresh[key], board[key], key)
        for row in board["models"]:
            check_row(self, row)
            self.assertTrue(row["excluded"] or row["usd_per_second"], "a model that passed needs its normal price")

    def test_the_panel_is_the_shared_one_and_sees_a_dense_clip(self):
        self.assertEqual(clip.JUDGES, harness.JUDGES)
        self.assertGreaterEqual(harness.FPS, 8)

    def test_the_workflow_caps_spend_and_shares_the_billing_queue(self):
        text = (ROOT / ".github/workflows/reference-motion-board.yml").read_text()
        for needed in ("group: video-board-billing", "--max-models 1 --keep-board", "--max-usd", "  # schedule:", "if: always()"):
            self.assertIn(needed, text)


if __name__ == "__main__":
    unittest.main()

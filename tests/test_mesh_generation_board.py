"""The mesh-generation board harness: the pool rule, request shaping, the panel, scoring, items."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import unittest
from unittest.mock import patch
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "boards" / "mesh-generation"
_SPEC = importlib.util.spec_from_file_location("mesh_generation_harness", BOARD / "harness.py")
harness = importlib.util.module_from_spec(_SPEC)
sys.modules["mesh_generation_harness"] = harness
_SPEC.loader.exec_module(harness)

#: fal's input schemas for six image-to-3d endpoints (recorded 2026-12-06, refs resolved).
SCHEMAS = json.loads((ROOT / "tests" / "fixtures" / "fal_mesh_schemas.json").read_text(encoding="utf-8"))
URL = "https://fal.media/photo.png"


class PoolTests(unittest.TestCase):
    def test_requests_are_what_a_product_sends(self):
        # The exact bodies a product's request builder sends for the same six schemas.
        self.assertEqual(
            {"enable_safety_checker": True, "image_urls": [URL], "quality_mesh_option": "50K Triangle", "material": "PBR", "geometry_file_format": "glb"},
            harness.mesh_inputs(SCHEMAS["fal-ai/hyper3d/rodin/v2.5"], URL),
        )
        self.assertEqual(
            {"enable_safety_checker": True, "image_url": URL, "face_count": 100000, "enable_pbr": False, "enable_texture": True, "export_format": "glb"},
            harness.mesh_inputs(SCHEMAS["hitem3d/hi3d/v3.0/image-to-3d"], URL),
        )
        self.assertEqual(
            {"enable_safety_checker": True, "image_url": URL, "target_polycount": 50000, "enable_pbr": False, "should_texture": True},
            harness.mesh_inputs(SCHEMAS["meshy/v7.1/image-to-3d"], URL),
        )
        self.assertEqual(
            {"enable_safety_checker": True, "image_url": URL, "face_limit": 50000, "pbr": False, "texture": True},
            harness.mesh_inputs(SCHEMAS["tripo3d/h3.5/image-to-3d"], URL),
        )

    def test_no_safety_checker_is_refused(self):
        for endpoint in ("fal-ai/trellis-2", "fal-ai/hunyuan-3d/v3.1/pro/image-to-3d"):
            with self.assertRaises(harness.Refused):
                harness.mesh_inputs(SCHEMAS[endpoint], URL)

    def test_no_polycount_or_image_input_is_refused(self):
        with self.assertRaises(harness.Refused):
            harness.mesh_inputs({"enable_safety_checker": {}, "image_url": {}}, URL)
        with self.assertRaises(harness.Refused):
            harness.mesh_inputs({"enable_safety_checker": {}, "face_count": {}}, URL)

    def test_the_pool_is_commercial_single_photo_and_never_tencent(self):
        tripo = SCHEMAS["tripo3d/h3.5/image-to-3d"]
        self.assertTrue(harness.in_pool({"endpoint": "tripo3d/h3.5/image-to-3d", "license": "commercial"}, tripo))
        self.assertFalse(harness.in_pool({"endpoint": "tripo3d/h3.5/image-to-3d", "license": ""}, tripo))
        self.assertFalse(harness.in_pool({"endpoint": "fal-ai/hunyuan3d/v2/mini", "license": "commercial"}, tripo))
        self.assertFalse(harness.in_pool({"endpoint": "tripo3d/h3.5/multiview-to-3d", "license": "commercial"}, tripo))
        self.assertFalse(harness.in_pool({"endpoint": "fal-ai/trellis-2", "license": "commercial"}, SCHEMAS["fal-ai/trellis-2"]))

    def test_the_request_schema_need_not_take_a_prompt(self):
        doc = {"components": {"schemas": {
            "TripoInput": {"properties": {"image_url": {}, "face_limit": {"$ref": "#/components/schemas/Faces"}}},
            "Faces": {"type": "integer", "maximum": 20000},
        }}}
        props = harness.request_props(doc)
        self.assertEqual(20000, props["face_limit"]["maximum"])
        self.assertEqual(("face_limit", 20000, 20000), harness.polycount(props))

    def test_the_model_file_is_read_from_any_output_field(self):
        self.assertEqual("u1", harness.glb_url({"model_mesh": {"url": "u1"}}))
        self.assertEqual("u2", harness.glb_url({"model_glb": {"url": "u2"}, "model_mesh": {"url": "u3"}}))
        with self.assertRaises(RuntimeError):
            harness.glb_url({"images": []})
        self.assertTrue(harness.is_glb(b"glTF" + (2).to_bytes(4, "little") + b"\0" * 4))
        self.assertFalse(harness.is_glb(b"PK\x03\x04" + b"\0" * 8))


class PanelTests(unittest.TestCase):
    def test_the_panel_takes_the_median_per_criterion_and_needs_two_answers(self):
        got = harness.panel([{"shape": 2, "legibility": 1, "scale": 2}, {"shape": 1, "legibility": 1, "scale": 2}, {"shape": 2, "legibility": 0, "scale": 1}])
        self.assertEqual({"shape": 2, "legibility": 1, "scale": 2}, got)
        self.assertIsNone(harness.panel([{"shape": 2, "legibility": 2, "scale": 2}, None, None]))

    def test_the_label_is_named_when_the_product_prints_one(self):
        photos = {p["id"]: p for p in harness.items()["photos"]}
        self.assertIn('"MORNING"', harness.prompt_for(photos["mug"]))
        self.assertIn("no printed text", harness.prompt_for(photos["shoe"]))

    def test_an_unanswered_panel_is_an_error_not_a_fail(self):
        twin = harness.judged({"photo_id": "mug"}, {"shape": None, "legibility": None, "scale": None})
        self.assertTrue(twin["error"])
        twin = harness.judged({"photo_id": "mug"}, {"shape": 2, "legibility": 2, "scale": 1})
        self.assertEqual((True, False, round(5 / 6, 4)), (twin["passed"], twin["error"], twin["points"]))


class RowTests(unittest.TestCase):
    def _twin(self, shape, legibility, scale, error=False):
        if error:
            return {"photo_id": "mug", "passed": False, "error": True, "code": "TimeoutError"}
        scores = {"shape": shape, "legibility": legibility, "scale": scale}
        return {"photo_id": "mug", **scores, "points": harness.twin_points(scores), "passed": harness.passed(scores), "error": False, "delivered": True, "glb": True, "seconds_to_glb": 100.0}

    def _refusal(self):
        return {"photo_id": "plush", "delivered": False, "glb": False, "points": 0.0, "passed": False, "code": "http_422:content_policy_violation", "error": False}

    def test_the_score_is_mean_points_and_a_refusal_scores_zero(self):
        twins = [self._twin(2, 2, 2)] * 7 + [self._twin(2, 1, 2), self._twin(1, 0, 1), self._refusal()]
        row = harness.summarize({"endpoint": "tripo3d/h3.5/image-to-3d", "name": "Tripo H3.5"}, twins, None, 50000)
        self.assertEqual(0.7, row["pass_rate"])
        self.assertEqual(round((7 + 5 / 6 + 2 / 6) / 10, 4), row["score"])
        self.assertEqual(["http_422:content_policy_violation"], row["refusals"])
        self.assertEqual(50000, row["faces"])

    def test_more_than_one_unjudged_twin_excludes_the_row(self):
        twins = [self._twin(2, 2, 2)] * 8 + [self._twin(0, 0, 0, error=True)] * 2
        self.assertTrue(harness.summarize({"endpoint": "a/b", "name": "A"}, twins, None, None)["excluded"])

    def test_passers_rank_by_score_and_need_seven_of_ten(self):
        rows = [
            {"endpoint": "a/x", "score": 0.6, "pass_rate": 1.0, "excluded": False},
            {"endpoint": "b/x", "score": 0.8, "pass_rate": 0.7, "excluded": False},
            {"endpoint": "c/x", "score": 0.7, "pass_rate": 0.6, "excluded": False},
            {"endpoint": "d/x", "score": 0.9, "pass_rate": 1.0, "excluded": False},  # no longer on fal
        ]
        found = [{"endpoint": e} for e in ("a/x", "b/x", "c/x")]
        self.assertEqual(["b/x", "a/x"], [r["endpoint"] for r in harness.passers({"models": rows}, found)])

    def test_a_weekly_run_scores_only_new_and_retryable_endpoints(self):
        results = {"models": [{"endpoint": "a/x", "excluded": False}, {"endpoint": "b/x", "excluded": True, "attempts": 1}, {"endpoint": "c/x", "excluded": True, "attempts": 3}]}
        found = [{"endpoint": e} for e in ("a/x", "b/x", "c/x", "d/x")]
        self.assertEqual(["b/x", "d/x"], [c["endpoint"] for c in harness.pick(results, found, set(), rescore=False)])

    def test_prices_are_due_when_missing_unbilled_or_old(self):
        bill = lambda at, ok=True: {"tasks": [{"task_id": "r", "usd": 0.4, "seconds": None, "wall_s": 80.0, "ok": ok}], "billed_at": at}  # noqa: E731
        row = lambda e, b: {"endpoint": e, "score": 0.8, "pass_rate": 1.0, "excluded": False, **({"billing": b} if b else {})}  # noqa: E731
        results = {"models": [row("a/x", None), row("b/x", bill("2026-12-06T00:00:00Z", ok=False)), row("c/x", bill("2026-10-01T00:00:00Z")), row("d/x", bill("2026-12-01T00:00:00Z"))]}
        found = [{"endpoint": e} for e in ("a/x", "b/x", "c/x", "d/x")]
        due = harness.due_for_price(results, found, now=datetime(2026, 12, 6, tzinfo=UTC))
        self.assertEqual(["a/x", "b/x", "c/x"], sorted(r["endpoint"] for r in due))

    def test_each_twin_is_one_billed_fal_task(self):
        photo = harness.items()["photos"][0]
        with (
            patch.object(harness.clip, "fal_run", side_effect=lambda *a, task=None, **k: task.update(task_id="req-1", ok=True, wall_s=70.0) or {"model_mesh": {"url": "https://m/a.glb"}}),
            patch.object(harness.clip, "_fetch", return_value=b"not a glb"),
            patch.object(harness, "mesh_inputs", return_value={}),
        ):
            twin = harness.score_twin("vendor/mesh", {}, photo, {photo["id"]: "https://u"}, fal_key="k", api_key="k", keep=None)
        self.assertEqual({"task_id": "req-1", "usd": None, "seconds": None, "wall_s": 70.0, "ok": True}, twin["task"])
        with patch.object(harness.clip, "fal_bills", return_value={"req-1": 0.4}):
            bill = harness.clip.billing([twin["task"]], "k")
        self.assertEqual([{"task_id": "req-1", "usd": 0.4, "seconds": None, "wall_s": 70.0, "ok": True}], bill["tasks"])

    def test_a_row_no_host_accepted_has_no_billing(self):
        refused = {"photo_id": "p", "delivered": False, "glb": False, "points": 0.0, "passed": False, "code": "x", "error": False, "task": harness.clip.new_task(None)}
        with patch.object(harness, "model_inputs", return_value={}), patch.object(harness, "score_twin", return_value=refused), \
                patch.object(harness.clip, "list_price", return_value=None), patch.object(harness, "polycount", return_value=("faces", 1, 50000)):
            row = harness.score_model({"endpoint": "v/m", "name": "M"}, {}, fal_key="k", api_key="k", concurrency=1, keep=None)
        self.assertNotIn("billing", row)


class BoardTests(unittest.TestCase):
    def test_a_changed_prompt_renderer_or_item_set_starts_a_new_board(self):
        fresh = harness.empty_results()
        self.assertEqual(fresh["prompt_sha256"], harness.PROMPT_SHA256)
        self.assertEqual("mesh_score", fresh["metric"])
        stale = {**fresh, "prompt_sha256": "0" * 64, "models": [{"endpoint": "a/x"}]}
        path = Path(self.id().replace(".", "_") + ".json")
        try:
            path.write_text(json.dumps(stale), encoding="utf-8")
            self.assertEqual([], harness.load_results(path)["models"])
        finally:
            path.unlink(missing_ok=True)

    def test_the_committed_board_matches_the_harness_identity(self):
        board = json.loads((BOARD / "results.json").read_text(encoding="utf-8"))
        fresh = harness.empty_results()
        for key in (*harness.IDENTITY, "object", "metric", "metric_direction", "datasets"):
            self.assertEqual(fresh[key], board[key], key)
        for row in board["models"]:
            judged = [t for t in row["twin_results"] if not t["error"]]
            self.assertEqual(len(row["twin_results"]), row["twins"])
            self.assertEqual(sum(t["passed"] for t in judged), row["passed"])
            self.assertEqual(row["errors"] > harness.MAX_ERRORS, row["excluded"])

    def test_four_sides_a_quarter_turn_apart(self):
        self.assertEqual([0, 90, 180, 270], [view["yaw"] for view in harness.VIEWS])


class ItemTests(unittest.TestCase):
    def test_photos_match_their_pinned_digests(self):
        self.assertIsNone(harness._verify_items())

    def test_ten_products_each_named_with_their_label(self):
        photos = harness.items()["photos"]
        self.assertEqual(10, len(photos))
        for photo in photos:
            if photo["label"]:
                self.assertIn(photo["label"], photo["product"])


@unittest.skipUnless(shutil.which("node") and (BOARD / "node_modules" / "three").exists(), "renderer needs node and npm ci")
class RendererTests(unittest.TestCase):
    def test_the_renderer_shoots_every_view(self):
        import struct
        import tempfile

        # A one-triangle GLB: the smallest model the renderer must shoot from every side.
        positions = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
        gltf = {
            "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "material": 0}]}], "materials": [{}],
            "buffers": [{"byteLength": len(positions)}], "bufferViews": [{"buffer": 0, "byteLength": len(positions)}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]}],
        }
        text = json.dumps(gltf).encode()
        text += b" " * (-len(text) % 4)
        body = b"".join([
            b"glTF", struct.pack("<II", 2, 12 + 8 + len(text) + 8 + len(positions)),
            struct.pack("<I", len(text)), b"JSON", text, struct.pack("<I", len(positions)), b"BIN\0", positions,
        ])
        self.assertTrue(harness.is_glb(body))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tri.glb"
            path.write_bytes(body)
            shots = harness.render(path, Path(tmp) / "out")
        self.assertEqual(len(harness.VIEWS), len(shots))
        self.assertTrue(all(shot[:2] == b"\xff\xd8" for shot in shots))


if __name__ == "__main__":
    unittest.main()

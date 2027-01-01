"""No board pays to test a model that a newer version replaced, renamed lines included."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

BOARDS = Path(__file__).resolve().parents[1] / "boards"
sys.path.insert(0, str(BOARDS))
import newest  # noqa: E402 - the boards folder is no package

LINES = {
    "v/flash-3": {"replaced_by": "v/neon", "decided_on": "2026-12-01", "source": "https://v.example/a"},
    "v/neon": {"replaced_by": "v/argon", "decided_on": "2026-12-31", "source": "https://v.example/b"},
    "v/argon": {},
    "v/argon-small": {},
    "kie:v/neon": {"replaced_by": "v/argon", "decided_on": "2026-12-31", "source": "https://v.example/b"},
}
#: An outdated one, a renamed one, one nobody placed, and the newest of two tiers.
FOUND = ["v/flash-3", "v/neon", "v/brand-new", "v/argon", "v/argon-small"]
MAY_RUN = {"v/argon", "v/argon-small"}


class NewestTests(unittest.TestCase):
    def test_reasons(self):
        self.assertEqual(
            "outdated: v/argon took its place (recorded 2026-12-01, https://v.example/a)",
            newest.why_not("v/flash-3", LINES),
        )
        self.assertIn("v/argon took its place", newest.why_not("kie:v/neon", LINES))
        self.assertIn("not known yet", newest.why_not("v/brand-new", LINES))
        for model in MAY_RUN:
            self.assertIsNone(newest.why_not(model, LINES))

    def test_two_that_name_each_other_end(self):
        loop = {"a": {"replaced_by": "b"}, "b": {"replaced_by": "a"}}
        self.assertIn("outdated", newest.why_not("a", loop))

    def test_a_list_that_cannot_be_read_stops_the_run(self):
        broken = [io.BytesIO(body) for body in (b"<html>", b"{}", b'{"models": {}}', b'{"models": []}', b"[]")]
        for answer in (urllib.error.URLError("down"), TimeoutError(), *broken):
            with (
                self.subTest(answer=answer),
                mock.patch.object(newest.urllib.request, "urlopen", side_effect=[answer]),
                self.assertRaises(SystemExit),
            ):
                newest.only(["v/argon"], key=str)


def _load(board: str):
    spec = importlib.util.spec_from_file_location(f"newest_{board.replace('-', '_')}", BOARDS / board / "harness.py")
    harness = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = harness
    spec.loader.exec_module(harness)
    return harness


#: board -> (the run's extra arguments, what stands in for its free reads)
BY_ID = {
    "content-safety-classification": ([], {"_models": [], "load_items": []}),
    "document-reading": ([], {"_fetch": b'{"data": []}', "load_pages": []}),
    "site-translation": (["--cache-dir", "TMP"], {"_models": None, "load_items": []}),
}
BY_ENDPOINT = {
    "mesh-generation": {"upload_items": {}},
    "sound-generation": {},
    "stylised-clip": {"upload": "https://x.example"},
    "talking-avatar": {"upload_items": {}},
}


class EveryBoardTests(unittest.TestCase):
    """Each harness's own ``main`` with a made-up candidate list: only the newest reach the paid call."""

    def _paid(self, harness, argv: list[str], patches: dict, *, paid: str = "score_model", model=None) -> set[str]:
        asked: set[str] = set()

        def pay(*args, **kwargs):
            asked.add(model(args))
            raise ValueError("stop before any money")

        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(harness, name, **({"side_effect": value} if callable(value) else {"return_value": value})))
            stack.enter_context(mock.patch.object(harness, paid, side_effect=pay))
            stack.enter_context(mock.patch.object(newest, "read", return_value=LINES))
            stack.enter_context(mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "k", "FAL_API_KEY": "k", "KIE_API_KEY": ""}))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            with contextlib.suppress(SystemExit, ValueError):
                harness.main([arg.replace("TMP", tmp) for arg in argv])
        return asked

    def test_boards_of_language_models(self):
        for board, (extra, patches) in BY_ID.items():
            with self.subTest(board=board):
                harness = _load(board)
                rows = [{"id": name, "pricing": {"prompt": "0", "completion": "0"}} for name in FOUND]
                patches = {**patches, "candidates": rows}
                if "_models" in patches and hasattr(harness, "JUDGES"):
                    patches["_models"] = [{"id": judge} for judge in harness.JUDGES]
                patches = {name: value for name, value in patches.items() if hasattr(harness, name)}
                if board == "document-reading":
                    patches["pick"] = lambda _results, found, **_: found
                name = (lambda args: args[1]["id"]) if board == "document-reading" else (lambda args: args[0]["id"])
                asked = self._paid(harness, ["run", "--results", "TMP/r.json", *extra], patches, model=name)
                self.assertTrue(asked)
                self.assertLessEqual(asked, MAY_RUN)

    def test_boards_of_media_models(self):
        rows = [{"endpoint": name, "name": name, "arena_rank": 1, "arena_name": name} for name in FOUND]
        for board, patches in BY_ENDPOINT.items():
            with self.subTest(board=board):
                harness = _load(board)
                patches = {**patches, "candidates": rows, **({"_verify_items": None} if hasattr(harness, "_verify_items") else {})}
                if hasattr(harness, "pick"):
                    patches["pick"] = lambda _results, found, *_, **__: found
                with mock.patch.object(getattr(harness, "clip", harness), "pick", side_effect=lambda _r, found, *_, **__: found), \
                        mock.patch.object(getattr(harness, "clip", harness), "list_price", return_value=None, create=True):
                    if board == "sound-generation":
                        patches["within_budget"] = lambda todo, *_: (todo, [])
                        patches["estimate_usd"] = 0.0
                        patches["decoy_pairs"] = []
                        patches["decoy_check"] = {"judged": 0, "false_yes": 0}
                    asked = self._paid(harness, ["run", "--results", "TMP/r.json"], patches, model=lambda args: args[0]["endpoint"])
                self.assertTrue(asked)
                self.assertLessEqual(asked, MAY_RUN)

    def test_quick_decision(self):
        harness = _load("quick-decision")
        rows = [{"id": name, "created": 0, "supported_parameters": ["reasoning"], "reasoning": {}} for name in FOUND]
        for command in ("run", "decisions"):
            with (
                self.subTest(command=command),
                mock.patch.object(harness, "_catalog", return_value=rows),
                mock.patch.object(harness, "pick", side_effect=lambda found, *_, **__: found),
                mock.patch.object(newest, "read", return_value=LINES),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                args = mock.Mock(models="v/neon,v/argon", rescore=True)
                todo = harness.jobs(command, args, {"models": [], "decision_models": []})
                self.assertEqual(["v/argon"], [model["id"] for model, _ in todo])

    def test_reranking_named_and_served(self):
        harness = _load("reranking")
        for extra in ([], ["--model", "v/neon", "--model", "v/argon"]):
            with self.subTest(extra=extra):
                asked = self._paid(
                    harness, ["run", "--results", "TMP/r.json", *extra], {"candidates": FOUND}, model=lambda args: args[1]
                )
                self.assertTrue(asked)
                self.assertLessEqual(asked, MAY_RUN)

    def test_design_taste_named_and_weekly(self):
        harness = _load("design-taste")
        catalog = [
            {"id": name, "created": 1, "architecture": {"input_modalities": ["image"], "output_modalities": ["text"]}}
            for name in FOUND
        ]
        for extra in (["--limit", "9"], ["--model", "v/neon", "--model", "v/argon"]):
            answer = mock.MagicMock()
            answer.__enter__.return_value = io.BytesIO(json.dumps({"data": catalog}).encode())
            with (
                self.subTest(extra=extra),
                mock.patch.object(sys, "argv", ["harness.py", "--archive", "none", *extra]),
                mock.patch.object(harness.urllib.request, "urlopen", return_value=answer),
            ):
                harness.main, real = (lambda _argv: real()), harness.main
                asked = self._paid(harness, [], {"images": {}}, paid="score", model=lambda args: args[0])
                harness.main = real
                self.assertTrue(asked)
                self.assertLessEqual(asked, MAY_RUN)


if __name__ == "__main__":
    unittest.main()

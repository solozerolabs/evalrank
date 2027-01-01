#!/usr/bin/env python3
"""EvalRank reference-motion board: one photo plus one silent guide clip becomes a new clip.

The photo gives the looks (person, clothes, product, place); the guide clip gives only the action,
its timing and the camera path. Every candidate makes 8 clips (``items.json``): 4 tall, 4 wide,
5 s, 720p or the next size up, hardest first, from the same kind of request a product sends (``reference_inputs``).

A clip PASSES only when every check passes:

* delivered: fal returned a video (a refusal of valid inputs fails the clip);
* format: the asked shape, 5 s within tolerance, and no audio once the delivery step has run
  (``deliver`` drops the audio track, so a model that always adds sound is not failed for it);
* no_cut: no sudden picture change the guide lacks, measured on EVERY frame (``jumps``);
* action, subject, intact: a three-maker vision panel, shown the photo, the guide and
  ``FPS`` frames a second of the clip, each labelled with its time. Two judges that find a fault
  fail the clip. A fault only one reports is put to the other two, and stands if either agrees.

The panel also rates the clip 1-5 (``quality``). The metric is ``motion_score``: the mean over
judged clips of ``quality / 5`` for a pass and 0 for a fail. ``pass_rate`` is beside it.

Candidates are discovered every run with no hand list: the LMArena video-edit ranking, then its
image-to-video ranking for a model the first does not list, each joined to a live fal endpoint
whose own input schema takes the request.

Money: a model stops at its second failed clip; a maker is done once one of its models passes; once
two makers pass, only makers on the US and EU list are tried, until one of them passes; ``--max-usd`` counts every job from before it is sent, at a deliberately
high estimate. ``state.json`` beside the results is written before and after every paid step, so a
killed run resumes: a finished clip is not made again, an accepted job is polled, and a job whose
fate is unknown is never sent again unless ``--resend-unknown`` says so.

Usage (stdlib + ffmpeg/ffprobe; needs FAL_API_KEY and OPENROUTER_API_KEY)::

    python3 harness.py candidates                                   # free: the queue and who is left out
    python3 harness.py run --results results.json --max-usd 60
    python3 harness.py reprice --results results.json --max-usd 10
    python3 harness.py calibrate --sample labelled.jsonl --answers answers.jsonl --max-usd 15
"""

from __future__ import annotations

import argparse
import concurrent.futures
import functools
import hashlib
import importlib.util
import json
import os
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The fal queue, upload, probe, panel transport and billing plumbing is the stylised-clip board's,
# loaded by path; its harness version is part of this board's identity below.
_SPEC = importlib.util.spec_from_file_location("_reference_motion_clip", HERE.parent / "stylised-clip" / "harness.py")
clip = importlib.util.module_from_spec(_SPEC)
sys.modules.setdefault("_reference_motion_clip", clip)
_SPEC.loader.exec_module(clip)
Refused = clip.Refused

HARNESS_VERSION = f"3+clip{clip.HARNESS_VERSION}"
ITEMS = HERE / "items.json"
ARENA_BOARDS = ("video_edit", "image_to_video")  # the closest public job first
FAL_CATEGORIES = ("image-to-video", "video-to-video")
TASKS = ("reference-to-video", "motion-control")
JUDGES = clip.JUDGES
JUDGE_EFFORT = clip.JUDGE_EFFORT
MAX_ERRORS = 1
MAX_FAILS = 2  # the second failed clip puts PASS_BAR out of reach
HARDEST = 2  # the first clips of ``items.json``, played one at a time: a weak model ends there
PASS_BAR = 0.875  # 7 of 8
MAKERS_TO_PASS = 2
#: LMArena organizations on the US and EU list. One left off only makes a round longer.
US_EU_MAKERS = frozenset({"bfl", "google", "heygen", "krea", "meta", "nvidia", "openai", "runway", "xai"})
TRIES = 2  # new requests per clip and run, after one fal itself reports as failed (fal does not bill those)
#: fal's final answer when the provider behind it was down: nothing was made and nothing is billed.
OUTAGES = frozenset({"downstream_service_unavailable", "downstream_service_error"})
FPS = 8  # frames a second the panel sees of the clip
GUIDE_SHOTS = 10  # frames the panel sees of the guide
SHOT_SIDE, GUIDE_SIDE = 400, 240  # the frames' short side in pixels
SHORTER_OK, LONGER_OK = 0.25, 0.5  # seconds
ASPECT_SLACK = 0.03  # encoders round each edge to a multiple of 8 or 16

_IMAGE_KEYS = ("reference_image_urls", "image_urls")
_VIDEO_KEYS = ("reference_video_urls", "video_urls")
#: The pairs of reference lists a schema may name.
REFERENCE_KEYS = (
    ("reference_image_urls", "reference_video_urls"),
    ("image_urls", "video_urls"),
    ("image_urls", "reference_video_urls"),
)
_OFF_KEYS = ("generate_audio", "audio", "enable_audio", "with_audio", "caption", "captions", "enable_captions", "add_captions")

PROMPT = (
    "Take the subject, clothes, product and setting from every reference image. Take only the"
    " action, timing and camera path from the reference video, not its people, clothes, background"
    " or text.\n\n{direction}"
)
#: What each check means, in the first prompt and again in the second look.
CHECK_TEXT = {
    "action": (
        "'followed' if the clip does what the direction asks, from start to finish, with"
        " roughly the guide's timing and camera movement. 'not_followed' if a step is missing, wrong or"
        " in the wrong order, or the camera does something else."
    ),
    "subject": (
        "'kept' if the people, products and place are the photo's and there is the right"
        " number of each through the whole clip. 'changed' if there is a second copy of a person or"
        " product, if one is missing, or if its identity, clothes, colour, shape or material is not the"
        " photo's. A detail the photo cannot show may be invented."
    ),
    "intact": (
        "'broken' if, at any time, something melts, smears or merges into another thing,"
        " appears from nowhere, vanishes, fades in, swaps for another thing, or jumps to another place"
        " or into a hand between two frames; if a person has an extra, missing or deformed hand, arm,"
        " finger or face; if objects pass through each other; or if anything of the guide's scene shows."
        " Otherwise 'intact'. These are NOT faults: motion blur, a thing that enters or leaves at the"
        " edge of the picture, a thing uncovered by what was in front of it, a liquid that flows, food"
        " that is moved by a spoon and keeps its shape, and a change the direction asks for."
    ),
}
JUDGE_PROMPT = (
    "You check one AI-generated video clip for faults a viewer would notice. You are shown a"
    " reference PHOTO, a few frames of a GUIDE video, and then the CLIP as many frames in order,"
    " each with its time. The clip should show the photo's subject, clothes, product and place,"
    " doing the action the DIRECTION describes with the guide's timing and camera path. Nothing"
    " else of the guide (its people, clothes, objects, table or room) may appear in the clip.\n"
    "Most faults last a fraction of a second. Go through the clip frame by frame and compare each"
    " frame with the one before it. Count the people, hands, products and containers in each part"
    " of the clip. First write in `timeline` what happens, with times, and every place where"
    " something changes that the action does not explain. Then answer.\n"
    f"1. action: {CHECK_TEXT['action']}\n2. subject: {CHECK_TEXT['subject']}\n3. intact: {CHECK_TEXT['intact']}\n"
    "4. quality: 5: reads as real footage of this subject doing this action; 4: a small flaw most"
    " viewers miss; 3: plausible but stiff or odd; 2: a clear fault; 1: unusable.\n"
    "Reply with the JSON object only."
)
JUDGE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "motion_check",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "timeline": {"type": "string"},
                "action": {"type": "string", "enum": ["followed", "not_followed"]},
                "subject": {"type": "string", "enum": ["kept", "changed"]},
                "intact": {"type": "string", "enum": ["intact", "broken"]},
                "quality": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
                "notes": {"type": "string"},
            },
            "required": ["timeline", "action", "subject", "intact", "quality", "notes"],
            "additionalProperties": False,
        },
    },
}
GOOD = {"action": "followed", "subject": "kept", "intact": "intact"}
CHECKS = ("delivered", "format", "no_cut", *GOOD)
SECOND_PROMPT = (
    "You check a REPORT about one AI-generated video clip. You are shown a reference PHOTO, a few"
    " frames of a GUIDE video, and then frames of the CLIP in order, each with its time. The clip"
    " should show the photo's subject, clothes, product and place, doing the action the DIRECTION"
    " describes with the guide's timing and camera path. Nothing else of the guide may appear in the"
    " clip.\n"
    "The report names faults in the clip. It may be right or wrong. Look at the frames yourself."
    " First write in `seen`, for each fault the report names, what you find when you go through those"
    " frames one after another and follow the things it names: their number, outline, size, colour and"
    " texture, whether each frame follows from the one before, and whether each part of a person or"
    " product fits its other parts and the PHOTO. Give times. A check sets no least size or length for"
    " a fault, and only the exceptions written in it are not faults. Then answer for each check below:"
    " 'breaks' if the reported fault is really there and it breaks the check as the check is written"
    " here, otherwise 'holds'.\n"
)
SECOND_S = 0.5  # seconds of the clip shown on each side of a time the report names

# The jump measure: a block of the small picture (1/64 of the long side) that changes by JUMP_STEP
# of 255 in one frame, and by JUMP_ALONE times more than in any of the JUMP_NEAR frames around it.
# Motion, pans and shakes change a block over several frames; a cut or a teleport does it once.
JUMP_SIDE, JUMP_STEP, JUMP_ALONE, JUMP_NEAR = 64, 20, 3, 4
JUMP_AREA = 0.08  # the share of blocks that makes a jump
GUIDE_JUMP_AREA = 0.04  # a guide is read with a lower bar, so a cut the clip copied is excused
GUIDE_JUMP_S = 0.35  # how far apart the copied cut may be
#: The first look alone: answers to it stay valid when only the second look changes.
FIRST_SHA256 = hashlib.sha256(json.dumps([
    PROMPT, JUDGE_PROMPT, JUDGE_FORMAT, FPS, GUIDE_SHOTS, SHOT_SIDE, GUIDE_SIDE, SHORTER_OK, LONGER_OK, ASPECT_SLACK,
    JUMP_SIDE, JUMP_STEP, JUMP_ALONE, JUMP_NEAR, JUMP_AREA, GUIDE_JUMP_AREA, GUIDE_JUMP_S,
]).encode()).hexdigest()


def second_format(checks: list[str]) -> dict:
    """The second look's answer: what the frames show, and one decision per reported check."""
    fields = {"seen": {"type": "string"}, **{name: {"type": "string", "enum": ["breaks", "holds"]} for name in checks}}
    return {"type": "json_schema", "json_schema": {"name": "motion_report", "strict": True, "schema": {
        "type": "object", "properties": fields, "required": list(fields), "additionalProperties": False,
    }}}


SECOND_SHA256 = hashlib.sha256(json.dumps([SECOND_PROMPT, CHECK_TEXT, second_format(list(GOOD)), SECOND_S]).encode()).hexdigest()
PROMPT_SHA256 = hashlib.sha256((FIRST_SHA256 + SECOND_SHA256).encode()).hexdigest()


def items() -> dict:
    return json.loads(ITEMS.read_text(encoding="utf-8"))


def item_set_sha256(spec: dict) -> str:
    rows = [(i["id"], i["aspect"], i["direction"], i["still"]["sha256"], i["guide"]["sha256"]) for i in spec["items"]]
    return hashlib.sha256(json.dumps([rows, spec["seconds"], spec["resolution"]]).encode()).hexdigest()


def clip_key(endpoint: str, item: dict) -> str:
    """A paid clip's name in the journal and on disk. It holds a fingerprint of everything the clip
    was made from, so a changed item is a new clip and every other paid clip stays valid."""
    spec = items()
    made_from = [PROMPT, item["direction"], item["aspect"], item["still"]["sha256"], item["guide"]["sha256"], spec["seconds"], spec["resolution"]]
    return f"{endpoint}::{item['id']}::{hashlib.sha256(json.dumps(made_from).encode()).hexdigest()[:8]}"


# --- candidates -------------------------------------------------------------------------------

_REGIONS = {"us", "eu", "global"}
_TIERS = {"pro", "max", "turbo", "lite", "fast", "standard", "master", "plus", "flash", "mini", "prime", "preview", "4k", "lora"}
_NOISE = {"video", "reference", "to", "image", "motion", "control", "fal", "ai", "the", "model"}


def parse_name(text: str) -> tuple[list[str], frozenset, frozenset, frozenset]:
    """``(brand words, versions, tiers, regions)`` of an arena name or an endpoint path."""
    aside = " ".join(re.findall(r"\(([^)]*)\)", text.lower()))
    main = re.sub(r"\([^)]*\)", " ", text.lower())
    split = lambda value: [t.strip(".") for t in re.split(r"[^a-z0-9.]+", re.sub(r"([a-z]{3,})(\d)", r"\1 \2", value)) if t.strip(".")]  # noqa: E731
    brand, versions, tiers, regions = [], set(), {t for t in split(aside) if t in _TIERS}, set()
    for token in split(main):
        if token in _TIERS:
            tiers.add(token)
        elif token in _REGIONS:
            regions.add(token)
        elif re.fullmatch(r"\d{6,8}", token) or token in _NOISE:
            continue  # a release date names no version
        elif re.search(r"\d", token):
            token = token.removeprefix("v") if re.fullmatch(r"v\d+(\.\d+)*", token) else token
            versions.add(re.sub(r"(\.0)+$", "", token))
        else:
            brand.append(token)
    return brand, frozenset(versions), frozenset(tiers), frozenset(regions)


def same_model(name: str, organization: str, row: dict) -> bool:
    """Whether a fal endpoint serves exactly this arena model: brand, version and tier all equal.

    Strict on purpose: a wrong join hands one model another's rank. The endpoint's first path
    part is its vendor, which is the brand when nothing else is (``kling/v4/...``). A sub-brand
    in front of the arena name ("Dreamina Seedance") may be absent when the vendor is the arena's
    organization. A tier may be written only in fal's display name ("[Pro]").
    """
    brand, versions, tiers, _ = parse_name(name)
    vendor, _, rest = row["endpoint"].partition("/")
    their_brand, their_versions, their_tiers, _ = parse_name(rest)
    shown_tiers = parse_name((row.get("name") or "").replace("(", " ").replace(")", " "))[2]
    if their_tiers | shown_tiers != tiers:
        return False
    if their_versions != versions and not (not their_versions and versions == {"1"}):
        return False
    plain = lambda text: re.sub(r"[^a-z]", "", text.lower())  # noqa: E731
    ours, theirs = "".join(brand), "".join(their_brand) or plain(vendor)
    if len(ours) < 3:  # noqa: PLR2004 - too short to tell models apart
        return False
    return theirs == ours or (len(brand) > 1 and theirs == "".join(brand[1:]) and plain(organization) == plain(vendor))


def fal_endpoints() -> list[dict]:
    """Every active fal endpoint that ends in one of ``TASKS``."""
    rows = {row["endpoint"]: row for category in FAL_CATEGORIES for row in clip.fal_endpoints(category)}
    return [row for key, row in sorted(rows.items()) if key.rsplit("/", 1)[-1] in TASKS]


def request_schema(doc: dict) -> tuple[dict, list[str]]:
    """The request's properties and the required ones with no default."""
    props = clip.resolve_props(doc)
    schemas = doc.get("components", {}).get("schemas", {})
    required = next((v.get("required", []) for k, v in schemas.items() if k.endswith("Input") and "prompt" in v.get("properties", {})), [])
    return props, [k for k in required if "default" not in (props.get(k) or {})]


def model_inputs(endpoint: str) -> tuple[dict, list[str]]:
    url = f"{clip.FAL_OPENAPI}?endpoint_id={urllib.parse.quote(endpoint, safe='/')}"
    return request_schema(json.loads(clip._retry(lambda: clip._fetch(url))))


def left_out(props: dict, required: list[str]) -> str | None:
    """Why a schema cannot take this board's request in both shapes, or None when it can."""
    spec = items()
    try:
        for aspect in ("9:16", "16:9"):
            body = reference_inputs(props, image="photo", guide="guide", seconds=spec["seconds"], aspect=aspect, direction="x")
    except Refused as exc:
        return str(exc)
    return f"needs_{missing[0]}" if (missing := [k for k in required if k not in body]) else None


def match(rows_by_board: dict[str, list[dict]], endpoints: list[dict], schema) -> tuple[list[dict], list[dict]]:
    """``(candidates, left out)`` in queue order. ``schema(endpoint)`` reads one live schema.

    A regional twin stands in only when fal has no base endpoint. Two endpoints that fit one
    name equally are no match.
    """
    found, out, seen = [], [], set()
    for board in ARENA_BOARDS:
        for row in sorted(rows_by_board[board], key=lambda r: r["rank"]):
            name, organization = row["model_name"], (row.get("organization") or "").lower()
            brand, versions, tiers, _ = parse_name(name)
            if (key := ("".join(brand), versions, tiers)) in seen:
                continue
            seen.add(key)
            base = {"model": name, "organization": organization, "arena": {"board": board, "name": name, "rank": row["rank"]}, "order": len(seen)}
            rows = [e for e in endpoints if same_model(name, organization, e)]
            rows = [e for e in rows if not parse_name(e["endpoint"])[3]] or rows
            reasons, fits = [], []
            for endpoint in (e["endpoint"] for e in rows):
                why = left_out(*schema(endpoint))
                fits += [endpoint] if why is None else []
                reasons += [f"{endpoint}: {why}"] if why else []
            if len(fits) == 1 and fits[0] not in {c["endpoint"] for c in found}:
                found.append({**base, "endpoint": fits[0]})
            else:
                out.append({**base, "why": "ambiguous: " + ", ".join(fits) if fits else "; ".join(reasons) or "no matching fal endpoint"})
    return found, out


def candidates() -> tuple[list[dict], list[dict]]:
    return match({board: clip.arena_rows(board) for board in ARENA_BOARDS}, fal_endpoints(), model_inputs)


# --- the request ------------------------------------------------------------------------------


def pick_resolution(props: dict) -> str:
    """``720p`` when offered, else the smallest ``<n>p`` with 720 < n <= 1080, spelled as the
    schema spells it ("768P"). ``Refused`` when there is none."""
    enum = (props.get("resolution") or {}).get("enum") or ()
    fits = {value: int(str(value)[:-1]) for value in enum if re.fullmatch(r"\d+[pP]", str(value)) and 720 <= int(str(value)[:-1]) <= 1080}  # noqa: PLR2004
    if not fits:
        raise Refused("no_resolution_720p_to_1080p")
    return min(fits, key=fits.__getitem__)


def reference_inputs(props: dict, *, image: str, guide: str, seconds: float, aspect: str, direction: str) -> dict:
    """The body a product sends: the photo and the guide as references, this exact shape and
    length, ``pick_resolution``, sound and captions off where the schema has the switch. ``Refused``
    when the schema cannot take it."""
    pair = next(((i, v) for i, v in REFERENCE_KEYS if i in props and v in props), None)
    if pair is None:
        raise Refused("no_photo_and_guide_lists")
    if aspect not in (props.get("aspect_ratio") or {}).get("enum", ()):
        raise Refused(f"no_aspect_ratio_{aspect}")
    if not isinstance(props.get("duration"), dict):
        raise Refused("no_duration")
    length = clip.shape_duration(props["duration"], seconds)
    if float(length["duration"]) != seconds:
        raise Refused(f"no_duration_{seconds}")
    prompt, limit = PROMPT.format(direction=direction), (props.get("prompt") or {}).get("maxLength")
    off = {k: False for k in _OFF_KEYS if (props.get(k) or {}).get("type") == "boolean"}
    return {
        "prompt": direction if isinstance(limit, int) and len(prompt) > limit else prompt,
        pair[0]: [image], pair[1]: [guide], "aspect_ratio": aspect, "resolution": pick_resolution(props), **length, **off,
    }


def item_inputs(schema: dict, item: dict, urls: dict) -> dict:
    return reference_inputs(
        schema, image=urls[item["still"]["file"]], guide=urls[item["guide"]["file"]], seconds=items()["seconds"], aspect=item["aspect"], direction=item["direction"],
    )


def model_refusal(exc: urllib.error.HTTPError) -> str | None:
    """The stylised-clip refusals, plus a 422 that rejects our valid photo or guide: a model that
    cannot take what a product sends fails the clip. A 422 on another field is our own error."""
    if (code := _stylised_refusal(exc)) is not None or exc.code != 422:  # noqa: PLR2004
        return code
    detail = exc.detail  # type: ignore[attr-defined]  # cached by _detail_once: a body reads once
    loc = detail.get("loc") or []
    ours = loc == ["body"] or any(part in (*_IMAGE_KEYS, *_VIDEO_KEYS) for part in loc)
    return f"http_422:{detail['type']}" if detail.get("type") in {"input_value_error", "value_error"} and ours else None


def _detail_once(exc: urllib.error.HTTPError) -> dict:
    if not hasattr(exc, "detail"):
        exc.detail = _stylised_detail(exc)  # type: ignore[attr-defined]
    return exc.detail  # type: ignore[attr-defined]


# --- money and the journal --------------------------------------------------------------------


class RunStop(Exception):
    """Stop the whole run: the spend limit, or a key fal or the panel refuses. ``code`` is the exit."""

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


MAKE_AT_ONCE = 4  # clips in flight when none is judged
UNKNOWN_UNIT_USD = 5.0  # a clip's reserve when fal's price is missing or in a unit this board does not know
JUDGE_USD_PER_FRAME = 0.01  # a panel's reserve; replaced by the bill when every judge answers


def reserve_usd(price: dict | None, seconds: float, resolution: str) -> float:
    """A deliberately high estimate of one clip's bill, guide seconds included. The board's
    key cannot read fal's bills, so this stays the amount ``--max-usd`` counts."""
    try:
        unit, each = str(price["unit"]).lower(), float(price["unit_price"])  # type: ignore[index]
    except (TypeError, KeyError, ValueError):
        return UNKNOWN_UNIT_USD
    both = 2 * seconds
    if "token" in unit:
        tokens = int(resolution[:-1]) ** 2 * 16 / 9 * both * 24 / 1024
        size = 1_000_000 if re.search(r"1m\b|million|1,?000,?000", unit) else 1000 if re.search(r"1k\b|thousand|1,?000", unit) else 0
        return round(each * tokens / size, 2) if size else UNKNOWN_UNIT_USD
    # Twice: some models list the price of a smaller picture.
    return round(2 * each * both, 2) if unit.rstrip("s") == "second" and each > 0 else UNKNOWN_UNIT_USD


class Journal:
    """``state.json``: every paid job from before it is sent, and what this round has spent.

    A job is ``claimed`` (sent, or about to be: its fate is unknown until fal answers),
    ``accepted`` (fal gave a receipt: poll it), ``made`` (the clip exists, not judged yet) or
    ``done``. ``path=None`` keeps it in memory.
    """

    def __init__(self, path: Path | None, *, max_usd: float, identity: str = "", resend_unknown: bool = False) -> None:
        self.path, self.max_usd, self.resend_unknown = path, max_usd, resend_unknown
        self.lock = threading.RLock()
        fresh = {"identity": identity, "round": 1, "open": False, "spent_usd": 0.0, "scored": [], "jobs": {}}
        saved = json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else fresh
        self.state = saved
        if saved["identity"] != identity:  # another board: its verdicts go, its paid clips and spend stay
            saved.update(identity=identity, scored=[])
            for job in saved["jobs"].values():
                job.pop("clip", None)

    def save(self) -> None:
        if self.path:
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.state, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            tmp.replace(self.path)

    def begin(self) -> None:
        """Open a round, or carry on with the one a killed run left open (its spend included)."""
        if not self.state["open"]:
            self.state.update(open=True, round=self.state["round"] + 1, spent_usd=0.0, scored=[])
        self.save()

    def end(self) -> None:
        self.state["open"] = False
        self.save()

    def committed(self) -> float:
        """This round's reserves and bills, plus the reserve of older jobs with no known end."""
        older = [j["reserve"] for j in self.state["jobs"].values() if j["status"] in {"claimed", "accepted"} and j["round"] != self.state["round"]]
        return self.state["spent_usd"] + sum(older)

    def spend(self, usd: float) -> None:
        with self.lock:
            if usd > 0 and self.committed() + usd > self.max_usd:
                raise RunStop(f"the next step could pass --max-usd {self.max_usd} (counted so far: {self.committed():.2f})", 3)
            self.state["spent_usd"] = round(self.state["spent_usd"] + usd, 6)
            self.save()

    def job(self, key: str) -> dict:
        return self.state["jobs"].get(key) or {}

    def claim(self, key: str, usd: float) -> None:
        with self.lock:
            self.spend(usd)
            tasks = self.job(key).get("tasks", [])
            self.state["jobs"][key] = {"status": "claimed", "reserve": usd, "round": self.state["round"], "claimed_at": clip._now(), "tasks": tasks}
            self.save()

    def update(self, key: str, **fields: object) -> None:
        with self.lock:
            self.state["jobs"][key].update(fields)
            self.save()

    def release(self, key: str, *, refund: bool) -> None:
        """The job is over with no clip. ``refund`` when it cannot have been billed."""
        with self.lock:
            job = self.state["jobs"][key]
            if refund and job["round"] == self.state["round"]:
                self.state["spent_usd"] = round(max(0.0, self.state["spent_usd"] - job["reserve"]), 6)
            job.update(status="over", receipt=None)
            self.save()

    def forget(self, endpoint: str) -> None:
        """A finished row holds everything: drop its jobs."""
        with self.lock:
            self.state["jobs"] = {k: j for k, j in self.state["jobs"].items() if k.split("::")[0] != endpoint}
            self.state["scored"].append(endpoint)
            self.save()


_CALL = threading.local()  # the journal, key and reserve of the job this thread is about to submit
_stylised_submit, _stylised_refusal, _stylised_detail = clip._submit, clip.model_refusal, clip._detail


def _journaled_submit(url: str, headers: dict[str, str], body: bytes) -> bytes:
    """``clip.fal_run``'s submit, written down first. An accepted job's receipt is replayed, so
    ``fal_run`` polls it instead of sending it again."""
    journal, key, usd = _CALL.job
    if (job := journal.job(key)).get("status") == "accepted":
        return json.dumps(job["receipt"]).encode()
    journal.claim(key, usd)
    try:
        raw = _stylised_submit(url, headers, body)
        receipt = json.loads(raw)
        receipt = {k: receipt[k] for k in ("request_id", "status_url", "response_url")}
    except urllib.error.HTTPError as exc:
        if exc.code < 500 and exc.code != 408 or exc.code == 503:  # noqa: PLR2004 - answered: not accepted
            journal.release(key, refund=True)
            if exc.code in {401, 402, 403}:
                raise RunStop(f"fal refused the key or the account (HTTP {exc.code})", 4) from exc
        raise
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, socket.gaierror | ConnectionRefusedError):  # never left this machine
            journal.release(key, refund=True)
        raise
    journal.update(key, status="accepted", receipt=receipt)
    return raw


# This board's own copy of the plumbing (loaded by path above).
clip._submit, clip.model_refusal, clip._detail = _journaled_submit, model_refusal, _detail_once


def _fal_failed(journal: Journal, key: str, fal_key: str, *, outage: bool) -> bool:
    """Whether fal itself says the accepted job ended in an error (nothing billed): in its status, or
    as a finished job whose result is a provider ``outage``. Any doubt is False: the job stays
    accepted and is polled again next run."""
    try:
        status = json.loads(clip._retry(lambda: clip._fetch(journal.job(key)["receipt"]["status_url"], headers=clip._fal_headers(fal_key))))
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return status.get("status") == "COMPLETED" and bool(outage or status.get("error") or status.get("error_type"))


NOT_MADE = "not_made"  # the provider was down for every request: no clip, and nothing said about the model


def make(journal: Journal, key: str, endpoint: str, payload: dict, usd: float, *, seconds: float, fal_key: str) -> dict:
    """One clip on fal: ``{"url", "seconds_to_video"}``, or ``{"code", "error"}``.

    ``error`` False is the model's own refusal. Everything else that goes wrong is an error:
    fal's reported failures are tried again here, the rest waits for the next run.
    """
    sent = 0
    while True:
        job = journal.job(key)
        if job.get("status") in {"made", "done"}:
            return job["made"]
        if job.get("status") == "claimed":
            if not journal.resend_unknown:
                return {"code": "unknown_job", "error": True}
            journal.release(key, refund=False)
        resumed = job.get("status") == "accepted"
        sent += not resumed
        _CALL.job, task, started = (journal, key, usd), clip.new_task(seconds), time.monotonic()
        over, answer = False, {}
        try:
            answer = {"url": clip.video_url(clip.fal_run(fal_key, endpoint, payload, task=task))}
            if not resumed:
                answer["seconds_to_video"] = round(time.monotonic() - started, 1)
        except RunStop:
            raise
        except Refused as exc:
            answer = {"code": str(exc), "error": False}
        except Exception as exc:  # noqa: BLE001 - trouble on the way is an error, never a fail
            answer = {"code": f"http_{exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__, "error": True}
            outage = isinstance(exc, urllib.error.HTTPError) and exc.code >= 500 and clip._detail(exc).get("type") in OUTAGES  # noqa: PLR2004
            over = journal.job(key).get("status") == "accepted" and _fal_failed(journal, key, fal_key, outage=outage)
            if over and outage:
                answer["code"] = NOT_MADE
        if resumed:
            task["wall_s"] = None
        if task["task_id"] and (not answer.get("error") or over):
            journal.update(key, tasks=[*journal.job(key)["tasks"], task])
        if not answer.get("error"):
            if journal.job(key)["status"] == "over":  # refused at submit: nothing ran
                journal.update(key, status="done", made=answer)
            else:
                journal.update(key, status="made", made=answer, receipt=None)
            return answer
        if not over:
            return answer
        journal.release(key, refund=True)
        if sent >= TRIES:
            return answer


class Answers:
    """The answers file: one line before and one after every panel call, across all tries.

    A killed run reads back what it paid for. A call with no answer line keeps its reserve, so the
    file's total is never below the bill. ``path=None`` keeps nothing.
    """

    def __init__(self, path: Path | None) -> None:
        self.path, self.lock, self.saved, self.open = path, threading.Lock(), {}, {}
        self.usd = 0.0
        for line in path.read_text(encoding="utf-8").splitlines() if path and path.exists() else []:
            self._take(json.loads(line))

    def _take(self, row: dict) -> None:
        if "reserve" in row:
            self.open[row["call"]] = row["reserve"]
            self.usd += row["reserve"]
        else:
            reserve = self.open.pop(row["call"], 0.0)
            self.usd += (reserve if row["usd"] is None else row["usd"]) - reserve
            if row["verdict"] is not None:
                self.saved[tuple(row["key"])] = (row["verdict"], row["usd"])

    def ask(self, key: tuple[str, ...], reserve: float, call) -> tuple[dict | None, float | None]:
        if key in self.saved:
            return self.saved[key]
        number = f"{time.time_ns()}-{key[-1]}"
        self._write({"call": number, "reserve": reserve})
        got = call()
        self._write({"call": number, "key": list(key), "verdict": got[0], "usd": got[1]})
        return got

    def _write(self, row: dict) -> None:
        with self.lock:
            self._take(row)
            if self.path:
                with self.path.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(row, ensure_ascii=False) + "\n")


# --- the checks -------------------------------------------------------------------------------


def _ffmpeg(*args: str) -> bytes:
    return subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *args], check=True, capture_output=True).stdout


def deliver(raw: Path, out: Path) -> None:
    """What a product hands over: the picture as made, no audio track."""
    _ffmpeg("-i", str(raw), "-map", "0:v:0", "-c", "copy", "-an", str(out))


def format_ok(info: dict, aspect: str, seconds: float) -> bool:
    across, down = map(int, aspect.split(":"))
    if not info["width"] or not info["height"] or info["audio"]:
        return False
    shape = abs(info["width"] / info["height"] / (across / down) - 1) <= ASPECT_SLACK
    return shape and -SHORTER_OK <= info["seconds"] - seconds <= LONGER_OK


def jump_areas(frames: list[bytes]) -> list[float]:
    """For each step between two frames, the share of blocks that change there and only there."""
    steps = [[abs(a - b) for a, b in zip(x, y, strict=True)] for x, y in zip(frames, frames[1:], strict=False)]
    out = []
    for i, step in enumerate(steps):
        near = steps[max(0, i - JUMP_NEAR) : i] + steps[i + 1 : i + 1 + JUMP_NEAR]
        alone = sum(1 for p, v in enumerate(step) if v >= JUMP_STEP and v >= JUMP_ALONE * max((n[p] for n in near), default=0))
        out.append(alone / len(step))
    return out


def measure_jumps(path: Path) -> tuple[tuple[float, float], ...]:
    """``(time, area)`` of every step of a video, each frame as it is in the file."""
    info = clip.probe(path)
    long_side, short_side = JUMP_SIDE, round(JUMP_SIDE * min(info["width"], info["height"]) / max(info["width"], info["height"]))
    w, h = (long_side, short_side) if info["width"] >= info["height"] else (short_side, long_side)
    raw = _ffmpeg("-i", str(path), "-an", "-fps_mode", "passthrough", "-vf", f"scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-")
    frames = [raw[i : i + w * h] for i in range(0, len(raw) - w * h + 1, w * h)]
    return tuple((round((i + 1) / len(frames) * info["seconds"], 2), round(area, 4)) for i, area in enumerate(jump_areas(frames)))


def jumps(path: Path, guide: Path) -> list[float]:
    """When (s) the picture suddenly changes with no such change near that time in the guide."""
    copied = [t for t, area in measure_jumps(guide) if area >= GUIDE_JUMP_AREA]
    return [t for t, area in measure_jumps(path) if area >= JUMP_AREA and all(abs(t - c) > GUIDE_JUMP_S for c in copied)]


def _shots(path: Path, work: Path, name: str, fps: float | None, side: int) -> list[tuple[float, bytes]]:
    """``(time, jpeg)`` at ``fps`` (None: a photo), the short side ``side`` pixels."""
    rate = f"fps={fps}," if fps else ""  # a photo lasts one frame: a rate would drop it
    _ffmpeg("-i", str(path), "-vf", f"{rate}scale='if(gt(iw,ih),-2,{side})':'if(gt(iw,ih),{side},-2)'", "-q:v", "4", str(work / f"{name}%03d.jpg"))
    return [(round(i / (fps or 1), 3), p.read_bytes()) for i, p in enumerate(sorted(work.glob(f"{name}*.jpg")))]


def _image(jpeg: bytes) -> dict:
    return {"type": "image_url", "image_url": {"url": clip._data_url(jpeg)}}


def _pictures(still: bytes, guide: list[tuple[float, bytes]], shots: list[tuple[float, bytes]]) -> list[dict]:
    content = [{"type": "text", "text": "PHOTO"}, _image(still)]
    for label, frames in (("GUIDE", guide), ("CLIP", shots)):
        for at, jpeg in frames:
            content += [{"type": "text", "text": f"{label} t={at:.2f}s"}, _image(jpeg)]
    return content


def _answer(api_key: str, model: str, content: list[dict], form: dict) -> tuple[dict | None, float | None]:
    """``(answer, cost)``: one judge's answer in ``form``; None for what it did not give."""
    body = json.dumps({
        "model": model,
        "max_tokens": 8000,
        "messages": [{"role": "user", "content": content}],
        "response_format": form,
        "provider": {"require_parameters": True},
        "reasoning": {"effort": JUDGE_EFFORT, "exclude": True},
    }).encode()
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    cost = None
    try:
        reply = json.loads(clip._retry(lambda: clip._fetch(f"{clip.OPENROUTER}/chat/completions", headers=headers, data=body)))
        usage = reply.get("usage") or {}
        cost = usage.get("cost")
        if usage.get("is_byok"):  # the provider bills its part apart
            cost = (cost or 0) + ((usage.get("cost_details") or {}).get("upstream_inference_cost") or 0)
        answer = json.loads(((reply.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 402}:
            raise RunStop(f"the panel's key or account was refused (HTTP {exc.code})", 4) from exc
        print(f"{model}: no answer (HTTP {exc.code})", file=sys.stderr)
        return None, cost
    except (OSError, ValueError, AttributeError, TypeError, clip.http.client.HTTPException) as exc:
        print(f"{model}: no answer ({type(exc).__name__})", file=sys.stderr)
        return None, cost
    fields = form["json_schema"]["schema"]["properties"]
    ok = isinstance(answer, dict) and all(answer.get(k) in f["enum"] for k, f in fields.items() if "enum" in f)
    return (answer if ok else None), cost


def judge(api_key: str, model: str, direction: str, still: bytes, guide: list[tuple[float, bytes]], shots: list[tuple[float, bytes]]) -> tuple[dict | None, float | None]:
    """One judge's first answer on one clip."""
    content = [{"type": "text", "text": JUDGE_PROMPT}, {"type": "text", "text": f"DIRECTION: {direction}"}, *_pictures(still, guide, shots)]
    return _answer(api_key, model, content, JUDGE_FORMAT)


def failed_checks(verdict: dict) -> list[str]:
    return [name for name, good in GOOD.items() if verdict[name] != good]


def second_look(api_key: str, model: str, report: dict, direction: str, still: bytes, guide: list[tuple[float, bytes]], shots: list[tuple[float, bytes]]) -> tuple[dict | None, float | None]:
    """Another judge's answer on the one fault report: per reported check, ``breaks`` or ``holds``."""
    checks = failed_checks(report)
    text = SECOND_PROMPT + "".join(f"{name}: {CHECK_TEXT[name]}\n" for name in checks) + "Reply with the JSON object only."
    fault = "\n".join(f"{name}: '{report[name]}'" for name in checks) + f"\n{report.get('notes', '')}\n{report.get('timeline', '')}"
    content = [{"type": "text", "text": part} for part in (text, f"DIRECTION: {direction}", f"REPORT:\n{fault}")]
    return _answer(api_key, model, [*content, *_pictures(still, guide, shots)], second_format(checks))


_TIMES = re.compile(r"(\d+(?:\.\d+)?)\s*(?:s|sec|seconds)?\s*(?:-|\u2013|to)\s*(?:t=)?(\d+(?:\.\d+)?)\s*(?:s|sec|seconds)\b|(\d+(?:\.\d+)?)\s*(?:s|sec|seconds)\b")


def named_shots(reason: str, shots: list[tuple[float, bytes]]) -> list[tuple[float, bytes]]:
    """The frames around the times a fault report names; all of them when it names none."""
    spans = [(float(a or one), float(b or one)) for a, b, one in _TIMES.findall(reason)]
    near = [shot for shot in shots if any(a - SECOND_S <= shot[0] <= b + SECOND_S for a, b in spans)]
    return near or shots


def panel(first: list[dict | None], second: list[dict | None] | None = None) -> dict:
    """Per check, whether the clip passes it, and the median quality of the first answers.

    Two judges that find a fault settle it: every check either of them fails is failed. A fault only
    one judge reports goes to ``second``, the other two judges' second look: it stands when either
    agrees. None (undecided) for all checks while a first answer is missing, and for the reported
    checks while a second one is."""
    if any(v is None for v in first):
        return dict.fromkeys((*GOOD, "quality"))
    out: dict = {name: all(v[name] == good for v in first) for name, good in GOOD.items()}
    if second is not None:
        for name in [name for name in GOOD if not out[name]]:
            out[name] = None if any(v is None for v in second) else all(v[name] == "holds" for v in second)
    return {**out, "quality": statistics.median(v["quality"] for v in first)}


def check_clip(raw: Path, item: dict, still: Path, guide: Path, seconds: float, *, journal: Journal, api_key: str, answers: Answers | None = None) -> dict:
    """Every check but ``delivered`` for one clip on disk. ``judge_usd`` is what was newly paid."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        deliver(raw, work / "clip.mp4")
        info = clip.probe(work / "clip.mp4")
        cuts = jumps(work / "clip.mp4", guide)
        shots = _shots(work / "clip.mp4", work, "f", FPS, SHOT_SIDE)
        guide_shots = _shots(guide, work, "g", GUIDE_SHOTS / clip.probe(guide)["seconds"], GUIDE_SIDE)
        photo = _shots(still, work, "p", None, SHOT_SIDE)[0][1]
    answers, direction = answers or Answers(None), item["direction"]
    about = (hashlib.sha256(raw.read_bytes()).hexdigest(), hashlib.sha256(direction.encode()).hexdigest()[:16])
    paid = 0.0

    def ask(calls: dict[tuple[str, ...], object], frames: int) -> list[dict | None]:
        nonlocal paid
        new, each = [key for key in calls if key not in answers.saved], round(JUDGE_USD_PER_FRAME * frames / len(JUDGES), 4)
        journal.spend(each * len(new))
        with concurrent.futures.ThreadPoolExecutor(len(JUDGES)) as pool:
            got = dict(zip(calls, pool.map(lambda key: answers.ask(key, each, calls[key]), calls), strict=True))
        costs = [got[key][1] for key in new]
        if all(isinstance(cost, int | float) for cost in costs):
            journal.spend(min(0.0, sum(costs) - each * len(new)))
        paid += sum(cost or 0 for cost in costs)
        return [answer for answer, _ in got.values()]

    first = ask({
        (FIRST_SHA256, *about, model): lambda model=model: judge(api_key, model, direction, photo, guide_shots, shots) for model in JUDGES
    }, len(shots) + len(guide_shots))
    look = second = None
    if None not in first and len(finders := [(m, v) for m, v in zip(JUDGES, first, strict=True) if failed_checks(v)]) == 1:
        finder, report = finders[0]
        near, others = named_shots(report.get("notes", ""), shots), [m for m in JUDGES if m != finder]
        claim = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()[:16]
        second = ask({
            (SECOND_SHA256, *about, claim, model): lambda model=model: second_look(api_key, model, report, direction, photo, guide_shots, near) for model in others
        }, len(near) + len(guide_shots))
        look = {"reported_by": finder, "checks": failed_checks(report), "frames": len(near), "answers": [{"judge": m, "answer": v} for m, v in zip(others, second, strict=True)]}
    return {
        "format": format_ok(info, item["aspect"], seconds), "no_cut": not cuts, **panel(first, second), "cuts": cuts, "probe": info, "judge_usd": paid,
        "first_answers": [{"judge": m, "answer": v} for m, v in zip(JUDGES, first, strict=True)], "second_look": look,
    }


def verdict(checks: dict) -> tuple[bool, bool]:
    """``(passed, error)``: one failed check fails the clip; otherwise an undecided one is an error."""
    got = [checks[name] for name in CHECKS if name != "delivered"]
    return all(got), None in got and False not in got


# --- a row ------------------------------------------------------------------------------------


def fetch_clip(journal: Journal, key: str, url: str, folder: Path) -> Path:
    """The made clip in ``folder``; one already there is never fetched or paid for again."""
    path = folder / (key.replace("::", "__").replace("/", "__") + ".mp4")
    if not path.exists():
        try:
            data = clip._retry(lambda: clip._fetch(url))
        except urllib.error.HTTPError as exc:
            if exc.code in {403, 404, 410}:  # the host no longer keeps it: only a new clip helps
                journal.release(key, refund=False)
            raise
        part = path.with_suffix(".part")
        part.write_bytes(data)
        part.replace(path)
    return path


def make_clips(chosen: list[dict], cases: set[str], *, journal: Journal, fal_key: str, keep: Path) -> int:
    """Make clips and judge none, so they can be labelled by eye first. Every case is made, with
    no stop at a second fail. The jobs stay ``made`` for ``run`` to judge. 1 when a clip is missing."""
    spec = items()
    todo = [i for i in spec["items"] if not cases or i["id"] in cases]
    urls, jobs = upload_items(fal_key, todo), []
    for candidate in chosen:
        endpoint = candidate["endpoint"]
        schema, _ = model_inputs(endpoint)
        usd = reserve_usd(clip.list_price(fal_key, endpoint), spec["seconds"], pick_resolution(schema))
        jobs += [(endpoint, item, item_inputs(schema, item, urls), usd) for item in todo]

    def one(job: tuple) -> bool:
        endpoint, item, body, usd = job
        key = clip_key(endpoint, item)
        made = make(journal, key, endpoint, body, usd, seconds=spec["seconds"], fal_key=fal_key)
        try:
            code = made["code"] if "url" not in made else fetch_clip(journal, key, made["url"], keep).name
        except (OSError, clip.http.client.HTTPException) as exc:  # made and journaled: the next run fetches it
            made, code = {}, type(exc).__name__
        print(f"{key}: {code}", file=sys.stderr)
        return "url" in made

    with concurrent.futures.ThreadPoolExecutor(MAKE_AT_ONCE) as pool:
        return 0 if all(list(pool.map(one, jobs))) else 1


def play(candidate: dict, item: dict, schema: dict, urls: dict, usd: float, *, journal: Journal, fal_key: str, api_key: str, keep: Path | None, answers: Answers | None = None) -> dict:
    """One clip, made and judged, or read back from the journal."""
    spec, endpoint = items(), candidate["endpoint"]
    key = clip_key(endpoint, item)
    if (saved := journal.job(key).get("clip")) is not None:
        return saved
    base = {"case_id": item["id"], "aspect": item["aspect"], "passed": False, "error": False, "code": None}
    body = item_inputs(schema, item, urls)
    made = make(journal, key, endpoint, body, usd, seconds=spec["seconds"], fal_key=fal_key)
    if "url" not in made:
        out = {**base, "error": made["error"], "code": made["code"], "delivered": None if made["error"] else False}
        if not made["error"]:
            journal.update(key, status="done", clip=out)
        return out
    out = {**base, "delivered": True, **{k: made[k] for k in ("seconds_to_video",) if k in made}}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            raw = fetch_clip(journal, key, made["url"], keep or Path(tmp))
            checks = check_clip(raw, item, HERE / item["still"]["file"], HERE / item["guide"]["file"], spec["seconds"], journal=journal, api_key=api_key, answers=answers)
    except RunStop:
        raise
    except Exception as exc:  # noqa: BLE001
        return {**out, "error": True, "code": type(exc).__name__}
    passed, error = verdict(checks)
    out |= {**checks, "passed": passed, "error": error, "code": "panel_undecided" if error else None}
    if tasks := journal.job(key).get("tasks"):
        tasks[-1]["seconds"] = round(checks["probe"]["seconds"], 3)
    journal.update(key, **({} if error else {"status": "done", "clip": out}))
    return out


def play_model(todo: list[dict], play_one) -> tuple[list[dict], bool]:
    """Play clips until the second fail; ``(clips in item order, stopped)``.

    The ``HARDEST`` clips go one at a time. After them no more clips are in flight than fails are
    left before the stop, so a clip is never paid for after the result is known.
    """
    clips: dict[str, dict] = {}
    queue, running = list(todo), {}
    with concurrent.futures.ThreadPoolExecutor(MAX_FAILS) as pool:
        while True:
            fails = sum(not c["passed"] and not c["error"] for c in clips.values())
            room = 1 if len(clips) < HARDEST else MAX_FAILS - fails
            while queue and len(running) < room:
                item = queue.pop(0)
                running[pool.submit(play_one, item)] = item["id"]
            if not running:
                break
            ready, _ = concurrent.futures.wait(running, return_when=concurrent.futures.FIRST_COMPLETED)
            for job in ready:
                clips[running.pop(job)] = job.result()
    return [clips[i["id"]] for i in todo if i["id"] in clips], fails >= MAX_FAILS


def summarize(candidate: dict, clips: list[dict], stopped: bool, price: dict | None, resolution: str) -> dict:
    judged = [c for c in clips if not c["error"]]
    errors, passed = len(clips) - len(judged), sum(c["passed"] for c in judged)
    seconds = [c["seconds_to_video"] for c in clips if "seconds_to_video" in c]
    quality = [c["quality"] for c in judged if c.get("quality")]
    score = sum(c["quality"] / 5 for c in judged if c["passed"]) / len(judged) if judged else 0.0
    return {
        "model": candidate["model"],
        "host": "fal",
        "endpoint": candidate["endpoint"],
        "arena": candidate["arena"],
        "resolution": resolution,
        "score": round(score, 4),
        "pass_rate": round(passed / len(judged), 4) if judged else 0.0,
        "clips": len(clips),
        "passed": passed,
        "errors": errors,
        "stopped": stopped,
        "excluded": stopped or errors > MAX_ERRORS,
        "check_passes": {name: sum(c.get(name) is True for c in judged) for name in CHECKS},
        "quality_median": statistics.median(quality) if quality else None,
        "refusals": sorted({c["code"] for c in judged if c["delivered"] is False}),
        "seconds_to_video_p50": round(statistics.median(seconds), 1) if seconds else None,
        "list_price": price,
        "scored_at": clip._now(),
        "clip_results": [{k: c.get(k) for k in ("case_id", "aspect", "passed", "error", "code", *CHECKS, "quality", "first_answers", "second_look")} for c in clips],
    }


def upload_items(fal_key: str, rows: list[dict]) -> dict[str, str]:
    files = {i["still"]["file"]: i["still"]["content_type"] for i in rows} | {i["guide"]["file"]: "video/mp4" for i in rows}
    return {name: clip.upload(fal_key, (HERE / name).read_bytes(), kind, Path(name).name) for name, kind in files.items()}


def score_model(candidate: dict, urls: dict, *, journal: Journal, fal_key: str, api_key: str, keep: Path | None, answers: Answers | None = None) -> dict:
    spec, endpoint = items(), candidate["endpoint"]
    schema, _ = model_inputs(endpoint)
    price = clip.list_price(fal_key, endpoint)
    resolution = pick_resolution(schema)
    usd = reserve_usd(price, spec["seconds"], resolution)
    clips, stopped = play_model(spec["items"], lambda item: play(candidate, item, schema, urls, usd, journal=journal, fal_key=fal_key, api_key=api_key, keep=keep, answers=answers))
    if not stopped and (missing := [c["case_id"] for c in clips if c["code"] == NOT_MADE]):
        raise RuntimeError(f"undecided, the provider was down for {', '.join(missing)}")  # no row: a later run makes only these
    played = {c["case_id"] for c in clips}
    tasks = [t for key in (clip_key(endpoint, i) for i in spec["items"] if i["id"] in played) for t in journal.job(key).get("tasks", [])]
    return {**summarize(candidate, clips, stopped, price, resolution), **clip.row_billing(tasks)}


# --- a round ---------------------------------------------------------------------------------


def passers(results: dict, found: list[dict]) -> list[dict]:
    """Rows a pick could come from, best score first (undiscovered rows drop out)."""
    live = {c["endpoint"] for c in found}
    rows = [r for r in results["models"] if not r["excluded"] and r["pass_rate"] >= PASS_BAR and r["endpoint"] in live]
    return sorted(rows, key=lambda r: (-r["score"], r["endpoint"]))


def not_needed(results: dict, ahead: list[dict], candidate: dict) -> str | None:
    """Why what already passed ahead in the queue makes this candidate not worth its price.

    A maker needs one passing model. Once two makers pass, only a maker on the US and EU list
    still adds something, and only while none of the passing makers is on it.
    """
    passed = {r["endpoint"] for r in passers(results, ahead)}
    makers = {c["organization"] for c in ahead if c["endpoint"] in passed}
    if candidate["organization"] in makers:
        return "a better-ranked model of this maker passes"
    if len(makers) < MAKERS_TO_PASS:
        return None
    if makers & US_EU_MAKERS:
        return "two makers pass, one on the US and EU list"
    return None if candidate["organization"] in US_EU_MAKERS else "two makers pass; only the US and EU list is still tried"


def wants_score(results: dict, candidate: dict) -> bool:
    """A stopped row is final; a row left out for errors is tried again, as the other boards do."""
    row = next((r for r in results["models"] if r["endpoint"] == candidate["endpoint"]), None)
    if row and (row.get("stopped") or not row["excluded"]):
        return False
    return clip.attempts(results, row or candidate) <= clip.MAX_ATTEMPTS


def score_round(results: dict, found: list[dict], path: Path, journal: Journal, score, *, wanted: set[str], rescore: bool, max_models: int) -> int:
    """Score candidates in queue order, one model at a time, saving each row."""
    failed = played = 0
    for index, candidate in enumerate(found):
        endpoint = candidate["endpoint"]
        if (wanted and endpoint not in wanted) or endpoint in journal.state["scored"]:
            continue
        if not (wanted or rescore or wants_score(results, candidate)):
            continue
        if not wanted and (why := not_needed(results, found[:index], candidate)):
            print(f"{endpoint}: skipped, {why}", file=sys.stderr)
            continue
        if max_models and played == max_models:
            break
        played += 1
        prior = next((r for r in results["models"] if r["endpoint"] == endpoint), candidate)
        try:
            row = score(candidate)
        except RunStop:
            raise
        except Exception as exc:  # noqa: BLE001 - finish the other models before failing the run
            failed = 1
            failures = results.setdefault("failed_attempts", {})
            failures[endpoint] = failures.get(endpoint, 0) + 1
            print(f"{endpoint}: scoring failed ({type(exc).__name__}: {exc})", file=sys.stderr)
            clip.save(results, path)
            continue
        row["attempts"] = clip.attempts(results, prior)
        results.get("failed_attempts", {}).pop(endpoint, None)
        clip.save(clip.merge(results, [row]), path)
        if row["stopped"] or not row["excluded"]:
            journal.forget(endpoint)
        print(f"{endpoint}: score={row['score']} passed={row['passed']}/{row['clips']} stopped={row['stopped']} excluded={row['excluded']}", file=sys.stderr)
    if not played:
        print("no candidates to score", file=sys.stderr)
    return failed


def due_for_price(results: dict, found: list[dict], *, now: datetime, endpoint: str = "") -> list[dict]:
    """Passers whose last bill is 20 days old (each judged as the other boards judge a leader)."""
    return [row for row in passers(results, found) if clip.renewal_rows([row], now=now, endpoint=endpoint)]


def reprice_row(row: dict, *, journal: Journal, fal_key: str) -> dict:
    """One clip of the first brief: a fresh task line, priced by its reader. Not judged."""
    spec = items()
    item, key = spec["items"][0], f"{row['endpoint']}::price"
    urls, (schema, _) = upload_items(fal_key, [item]), model_inputs(row["endpoint"])
    body = item_inputs(schema, item, urls)
    made = make(journal, key, row["endpoint"], body, reserve_usd(row.get("list_price"), spec["seconds"], body["resolution"]), seconds=spec["seconds"], fal_key=fal_key)
    if "url" not in made:
        if not made["error"]:
            journal.update(key, status="over")
        raise RuntimeError(f"the renewal clip did not run ({made['code']})")
    task = journal.job(key)["tasks"][-1]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "clip.mp4"
        path.write_bytes(clip._retry(lambda: clip._fetch(made["url"])))
        task["seconds"] = round(clip.probe(path)["seconds"], 3)
    return {**row, "billing": clip.billing([task])}


# --- calibration -----------------------------------------------------------------------------


def calibrate(sample: list[dict], *, journal: Journal, api_key: str, answers: Answers | None = None) -> dict:
    """Run the checks on clips judged by eye; agreement per check, and the board's own bar.

    Rows: ``{"video", "still", "guide": paths, "direction", "aspect", "seconds", "passed": bool,
    "critical": bool, "labels": {check: bool}}``. ``labels`` holds only the checks the eye settled.
    The bar: no clip judged critical passes, and at least 90% of all clips get the eye's verdict.
    """
    tally: dict[str, dict[str, int]] = {}
    rows = []
    for row in sample:
        item = {"direction": row["direction"], "aspect": row["aspect"]}
        try:
            got = check_clip(Path(row["video"]), item, Path(row["still"]), Path(row["guide"]), row["seconds"], journal=journal, api_key=api_key, answers=answers)
        except RunStop as stop:
            print(f"stopped: {stop}", file=sys.stderr)
            break
        passed, undecided = verdict(got)
        got["passed"] = None if undecided else passed
        want = {**row["labels"], "passed": row["passed"]}
        for name, label in want.items():
            t = tally.setdefault(name, {"agree": 0, "disagree": 0, "undecided": 0})
            t["undecided" if got[name] is None else "agree" if got[name] == label else "disagree"] += 1
        rows.append({
            "video": row["video"], "critical": row.get("critical", False), "want": want,
            "got": {k: got[k] for k in (*CHECKS[1:], "passed", "quality", "cuts")}, "first_answers": got["first_answers"], "second_look": got["second_look"], "judge_usd": got["judge_usd"],
        })
        print(f"{row['video']}: want={row['passed']} got={got['passed']}", file=sys.stderr)
    wrong = [r for r in rows if r["got"]["passed"] != r["want"]["passed"]]
    agreement = round(1 - len(wrong) / len(rows), 4) if rows else 0.0
    critical = [r["video"] for r in wrong if r["critical"] and r["got"]["passed"] is not False]
    return {
        "per_check": tally, "clips": len(rows), "of": len(sample), "agreement": agreement, "critical_misses": critical,
        "misses": [r["video"] for r in wrong if not r["want"]["passed"]], "false_alarms": [r["video"] for r in wrong if r["want"]["passed"]],
        "prompt_sha256": PROMPT_SHA256, "meets_bar": len(rows) == len(sample) > 0 and not critical and agreement >= 0.9, "judge_usd": round(sum(r["judge_usd"] for r in rows), 4), "rows": rows,
    }


# --- the board file --------------------------------------------------------------------------


def empty_results() -> dict:
    spec = items()
    return {
        "object": "evalrank_reference_motion_board",
        "schema_version": "1",
        "harness_version": HARNESS_VERSION,
        "metric": "motion_score",
        "metric_direction": "higher",
        "prompt_sha256": PROMPT_SHA256,
        "item_set_sha256": item_set_sha256(spec),
        "judges": list(JUDGES),
        "judge_effort": JUDGE_EFFORT,
        "datasets": [{
            "dataset_id": spec["dataset_id"],
            "url": "boards/reference-motion/items.json",
            "sha256": hashlib.sha256(ITEMS.read_bytes()).hexdigest(),
            "license": spec["license"],
            "attribution": spec["attribution"],
            "items": len(spec["items"]),
        }],
        "updated_at": None,
        "models": [],
    }


IDENTITY = ("prompt_sha256", "item_set_sha256", "harness_version", "judges", "judge_effort")


def load_results(path: Path) -> dict:
    fresh = empty_results()
    if not path.exists():
        return fresh
    current = json.loads(path.read_text(encoding="utf-8"))
    return current if all(current.get(key) == fresh[key] for key in IDENTITY) else fresh


def _bad_file() -> str | None:
    for item in items()["items"]:
        for part in (item["still"], item["guide"]):
            if hashlib.sha256((HERE / part["file"]).read_bytes()).hexdigest() != part["sha256"]:
                return part["file"]
    return None


def main(argv: list[str] | None = None) -> int:  # noqa: C901, PLR0911, PLR0912 - one CLI
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("candidates", help="print the queue and the ranked models left out (free)")
    run = sub.add_parser("run")
    run.add_argument("--models", default="", help="comma-separated fal endpoints; default: the queue until the round stops")
    run.add_argument("--rescore", action="store_true")
    run.add_argument("--max-models", type=int, default=0, help="score at most this many models")
    run.add_argument("--keep-board", action="store_true", help="refuse instead of starting a new board when the prompt, items or panel changed")
    run.add_argument("--keep-clips", type=Path, default=None, help="save every clip here, and read back one that is already here")
    run.add_argument("--answers", type=Path, default=None, help="keep every panel answer here, and read back one already paid for")
    mak = sub.add_parser("make", help="make clips and judge none; a later run judges them and does not pay for them again")
    mak.add_argument("--models", required=True, help="comma-separated fal endpoints")
    mak.add_argument("--cases", default="", help="comma-separated item ids; default: all")
    mak.add_argument("--keep-clips", type=Path, required=True, help="where the clips go; give the later run the same folder")
    rep = sub.add_parser("reprice", help="re-measure passers' prices with one clip each")
    rep.add_argument("--endpoint", default="", help="renew only this passing endpoint when due")
    rep.add_argument("--max-models", type=int, default=1, help="0 = every passer that is due")
    for paid in (run, mak, rep):
        paid.add_argument("--results", type=Path, required=True)
        paid.add_argument("--resend-unknown", action="store_true", help="send again a job whose fate is unknown (it may have been billed)")
    cal = sub.add_parser("calibrate", help="the checks against clips judged by eye (panel cost only)")
    cal.add_argument("--sample", type=Path, required=True)
    cal.add_argument("--answers", type=Path, required=True, help="every panel answer, kept across tries; --max-usd counts all of it")
    for paid in (run, mak, rep, cal):
        paid.add_argument("--max-usd", type=float, required=True, help="stop before a step that could pass this")
    args = parser.parse_args(argv)

    if args.command == "candidates":
        found, out = candidates()
        for row in sorted([*found, *out], key=lambda r: r["order"]):
            print(f"{row['arena']['board']}#{row['arena']['rank']}\t{row['model']}\t{row.get('endpoint') or '- ' + row['why']}")
        return 0
    fal_key, api_key = os.environ.get("FAL_API_KEY", ""), os.environ.get("OPENROUTER_API_KEY", "")
    if (not api_key and args.command != "make") or (not fal_key and args.command != "calibrate"):
        print("error: FAL_API_KEY and OPENROUTER_API_KEY must both be set", file=sys.stderr)
        return 2
    if args.command == "calibrate":
        sample = [json.loads(line) for line in args.sample.read_text(encoding="utf-8").splitlines() if line.strip()]
        answers = Answers(args.answers)
        report = calibrate(sample, journal=Journal(None, max_usd=args.max_usd - answers.usd), api_key=api_key, answers=answers)
        report["usd_all_tries"] = round(answers.usd, 4)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report["meets_bar"] else 1
    if (bad := _bad_file()) is not None:
        print(f"error: {bad} does not match its pinned sha256", file=sys.stderr)
        return 2

    results = load_results(args.results)
    if args.command == "run" and args.keep_board and args.results.exists() and not results["models"] and json.loads(args.results.read_text(encoding="utf-8"))["models"]:
        print("error: the board's prompt, items or panel changed; rescoring every model is a manual run", file=sys.stderr)
        return 3
    identity = hashlib.sha256(json.dumps([results[key] for key in IDENTITY]).encode()).hexdigest()
    journal = Journal(args.results.with_name("state.json"), max_usd=args.max_usd, identity=identity, resend_unknown=args.resend_unknown)
    found, _ = candidates()
    failed = 0
    if args.command == "make":
        chosen = [c for c in found if c["endpoint"] in args.models.split(",")]
        unknown = {*args.models.split(",")} - {c["endpoint"] for c in chosen} | ({*filter(None, args.cases.split(","))} - {i["id"] for i in items()["items"]})
        if unknown:
            print(f"error: not in the queue or the items: {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
    journal.begin()
    try:
        if args.command == "make":
            args.keep_clips.mkdir(parents=True, exist_ok=True)
            failed = make_clips(chosen, {*filter(None, args.cases.split(","))}, journal=journal, fal_key=fal_key, keep=args.keep_clips)
        elif args.command == "reprice":
            due = due_for_price(results, found, now=datetime.now(UTC), endpoint=args.endpoint)
            for row in due[: args.max_models or None]:
                try:
                    clip.save(clip.merge(results, [reprice_row(row, journal=journal, fal_key=fal_key)]), args.results)
                    journal.state["jobs"].pop(f"{row['endpoint']}::price", None)
                    print(f"{row['endpoint']}: repriced", file=sys.stderr)
                except RunStop:
                    raise
                except Exception as exc:  # noqa: BLE001 - one model's failure never stops the run
                    failed = 1
                    print(f"{row['endpoint']}: reprice failed ({type(exc).__name__}: {exc})", file=sys.stderr)
            if not due:
                print("no prices due", file=sys.stderr)
        else:
            if args.keep_clips is not None:
                args.keep_clips.mkdir(parents=True, exist_ok=True)
            urls = functools.cache(lambda: upload_items(fal_key, items()["items"]))  # only when a model is played
            failed = score_round(
                results, found, args.results, journal,
                lambda candidate: score_model(candidate, urls(), journal=journal, fal_key=fal_key, api_key=api_key, keep=args.keep_clips, answers=Answers(args.answers)),
                wanted={name for name in args.models.split(",") if name}, rescore=args.rescore, max_models=args.max_models,
            )
    except RunStop as stop:
        print(f"stopped: {stop}", file=sys.stderr)
        failed = stop.code
    if args.command != "make":  # the round stays open: the run that judges these clips counts them too
        journal.end()
    print(f"counted against --max-usd: {journal.committed():.2f}", file=sys.stderr)
    return failed


if __name__ == "__main__":
    raise SystemExit(main())

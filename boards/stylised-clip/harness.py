#!/usr/bin/env python3
"""EvalRank stylised-clip board: image-to-video models animating a stylised character that speaks.

Every candidate fal endpoint animates 4 stylised stock stills (felt puppet, gouache, clay, paper
cut-out) x 2 spoken lines (one calm, one exclaimed): 8 clips, 5 s, vertical, audio on. The input
is shaped from the endpoint's own input schema exactly as a product would send it (image
key, 9:16, the highest ``<n>p`` up to 1080p, audio on, duration raised to the minimum and rounded
UP to an allowed length; a clip no length covers is refused). A model Kie also serves, cheaper
than on fal, is measured there too as its own ``host: "kie"`` row (``kie.py``). Every row bills
per task: ``billing.tasks`` holds each task's own bill.

A clip PASSES only when every check passes:

* delivered: fal returned a video (a refusal, e.g. a moderation 422, fails the clip);
* format: portrait frame, an audio track, at least ``MIN_SECONDS`` long (``ffprobe``);
* line: ``fal-ai/whisper`` transcribes the spoken line within ``MAX_WER`` word error;
* no text: a three-vendor vision panel, shown the still and one frame per second, finds no
  captions, subtitles, speech bubbles or letters that are not in the still (majority);
* identity: the same panel finds the character's design, outfit, hair, colours and art style
  unchanged (majority "same"; pose, expression and camera may change).

The board metric is the pass rate over the 8 clips: a unit interval, higher is better. A clip
that could not be judged (transport failure, fewer than two judge verdicts) is an error, not a
fail; a row with more than ``MAX_ERRORS`` errors is published with ``excluded: true``, never
ranked, and retried next run.

The entity name is the LMArena arena name (``candidates.json``, a reviewed map), so a row joins
the LMArena video families in EvalRank; the fal endpoint is row metadata.

Usage (stdlib + ffmpeg/ffprobe; needs FAL_API_KEY and OPENROUTER_API_KEY; KIE_API_KEY adds Kie)::

    python3 harness.py run --results results.json              # score every unscored candidate
    python3 harness.py run --results results.json --models alibaba/wan-3.0/image-to-video
    python3 harness.py candidates                              # the map, with fal status
    python3 harness.py calibrate --sample labelled.jsonl       # checks vs human-labelled clips
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import hashlib
import http.client
import json
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

HARNESS_VERSION = "1"
HERE = Path(__file__).resolve().parent
ITEMS = HERE / "items.json"
ARENA_ROWS = "https://datasets-server.huggingface.co/rows?dataset=lmarena-ai/leaderboard-dataset&config=image_to_video&split=latest"
FAL_QUEUE = "https://queue.fal.run"
FAL_API = "https://api.fal.ai/v1"
FAL_OPENAPI = "https://fal.ai/api/openapi/queue/openapi.json"
FAL_STORAGE = "https://rest.alpha.fal.ai/storage/upload/initiate?storage_type=fal-cdn-v3"
OPENROUTER = "https://openrouter.ai/api/v1"
TRANSCRIBER = "fal-ai/whisper"
JUDGES = ("anthropic/claude-sonnet-5.5", "google/gemini-3.8-flash", "openai/gpt-6.1-terra-pro")
JUDGE_EFFORT = "low"
MIN_JUDGES = 2
MAX_WER = 0.2
MIN_SECONDS = 4.5
MAX_ERRORS = 1
MAX_ATTEMPTS = 3  # exclusions and scoring exceptions share this limit
PASS_BAR = 0.875  # 7 of 8: the pass rate a consumer picking one clip model requires (7 of 8)
PRICE_LIFETIME = timedelta(days=28)
RENEWAL_LEAD = timedelta(days=8)  # weekly check plus a day for downstream readers
CLIP_TIMEOUT_SECONDS = 900
REQUEST_TIMEOUT_SECONDS = 180
RETRIES = 4
POLL_SECONDS = 5
BILL_WAIT_SECONDS = 600  # fal bills a task a little after its result
BILL_POLL_SECONDS = 30

# The product's motion prompt tail: style lock and no burned-in text.
SAFE_TAIL = (
    " Keep the character, set and lighting exactly as in the image. No music, no captions, no"
    " on-screen text."
)
JUDGE_PROMPT = (
    "You check one AI-generated video clip. The first image is the reference still the clip was"
    " animated from; the next images are frames from the clip, one per second, in order.\n"
    "Answer two questions.\n"
    "1. on_screen_text: true if ANY frame shows text that is not in the reference still:"
    " captions, subtitles, speech bubbles, titles, letters or words overlaid on or drawn into"
    " the picture. Text already in the still (for example on a screen) and unchanged does not"
    " count.\n"
    "2. identity: 'changed' if, in any frame, the character's clothing or accessories are added,"
    " removed or swapped, the hair changes (colour, length, shape), the art style or medium"
    " changes (for example paint becomes clean vector, felt becomes plastic), the character"
    " becomes a realistic human, or it becomes a different character. Otherwise 'same'. Facial"
    " features that animate as part of an expression do NOT count: a mouth opening, teeth, a"
    " tongue, eyebrows or eyelids appearing for an expression, blinking, hands or arms entering"
    " the frame for a gesture, and any change of pose, camera, crop or lighting.\n"
    "Reply with the JSON object only."
)
JUDGE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "clip_check",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "on_screen_text": {"type": "boolean"},
                "identity": {"type": "string", "enum": ["same", "changed"]},
                "notes": {"type": "string"},
            },
            "required": ["on_screen_text", "identity", "notes"],
            "additionalProperties": False,
        },
    },
}
CHECKS = ("delivered", "format", "line", "no_text", "identity")
_IMAGE_KEYS = ("image_url", "start_image_url")
_AUDIO_KEYS = ("generate_audio", "audio", "enable_audio", "with_audio")
_VERTICAL = ("9:16", "auto", "adaptive")
PROMPT_SHA256 = hashlib.sha256(json.dumps([SAFE_TAIL, JUDGE_PROMPT, JUDGE_FORMAT]).encode()).hexdigest()


class Refused(Exception):
    """The host refused or failed the request; ``args[0]`` is a short code."""


def _load_kie():
    """``kie.py`` beside this file, loaded by path like this harness itself (boards are not a
    package) and bound to this module's live namespace. Kie hosts this board only: the boards
    that reuse this plumbing never pass ``host="kie"``, and a person's likeness (the
    talking-avatar board) never goes to Kie (legal: Kie offers no DPA)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_stylised_clip_kie", HERE / "kie.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.bind(globals())
    return module


def _fetch(url: str, *, headers: dict[str, str] | None = None, data: bytes | None = None, method: str | None = None) -> bytes:
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # noqa: S310 - fixed https hosts
        return response.read()


def _retry(call):
    for attempt in range(RETRIES):
        try:
            return call()
        except urllib.error.HTTPError as exc:
            if exc.code not in {408, 429, 500, 502, 503, 504} or attempt + 1 == RETRIES:
                raise
        except (OSError, http.client.HTTPException):
            if attempt + 1 == RETRIES:
                raise
        time.sleep(2 ** (attempt + 1))
    raise AssertionError("unreachable")


def items() -> dict:
    return json.loads(ITEMS.read_text(encoding="utf-8"))


_STOP = {"image", "to", "video", "i2v", "us", "fal", "ai", "the"}
_VARIANT = {"pro", "max", "turbo", "lite", "fast", "standard", "lora", "reference", "edit", "extend", "master", "plus", "flash"}


def _tokens(text: str) -> list[str]:
    out = []
    for token in re.split(r"[^a-z0-9.]+", re.sub(r"\([^)]*\)", "", text.lower())):
        token = token.strip(".")
        if not token or token in _STOP:
            continue
        if re.fullmatch(r"v?\d+(\.\d+)*", token):
            token = re.sub(r"(\.0)+$", "", token.lstrip("v"))
        out.append(token)
    return out


def match_endpoint(arena_name: str, organization: str, endpoints: list[dict]) -> str | None:
    """The fal endpoint that serves an arena model, or None. A wrong join hands one model
    another's arena rank, so it is strict: version tokens equal, every brand word present
    (a leading sub-brand like "Dreamina" may be absent when the organization is in the
    endpoint), and a variant word ("pro") may be absent only from an endpoint with no variant.
    Ties go to an image-to-video path, then the shortest endpoint."""
    words = _tokens(arena_name)
    versions = {w for w in words if re.search(r"\d", w)}
    brand = [w for w in words if w not in versions]
    if not any(len(w) >= 3 and w not in _VARIANT for w in brand):
        return None
    org = re.sub(r"[^a-z0-9]", "", (organization or "").lower())
    ranked = []
    for row in endpoints:
        theirs = _tokens(row["endpoint"].replace("/", " ") + " " + (row.get("name") or ""))
        their_versions = {w for w in theirs if re.search(r"\d", w)}
        if their_versions != versions and not (not their_versions and versions == {"1"}):
            continue
        blob = "".join(theirs)
        missing = [w for w in brand if w not in blob]
        missing_brand = [w for w in missing if w not in _VARIANT]
        if missing_brand and not (missing_brand == brand[:1] and len(org) >= 3 and org in blob):
            continue
        if not any(len(w) >= 3 and w not in _VARIANT and w in blob for w in brand):
            continue
        extra_variants = {w for w in theirs if w in _VARIANT} - set(brand)
        if extra_variants and any(w in _VARIANT for w in missing):
            continue
        not_i2v = 0 if ("image-to-video" in row["endpoint"] or "i2v" in row["endpoint"]) else 1
        ranked.append((len(missing), not_i2v, len(extra_variants), len(row["endpoint"]), row["endpoint"]))
    ranked.sort()
    if not ranked or (len(ranked) > 1 and ranked[0][:4] == ranked[1][:4]):
        return None
    return ranked[0][4]


def join(arena: list[dict], endpoints: list[dict]) -> list[dict]:
    """Arena rows x fal endpoints -> candidates best-ranked first; an endpoint keeps its best name."""
    out, seen = [], set()
    for row in sorted(arena, key=lambda r: r["rank"]):
        endpoint = match_endpoint(row["model_name"], row.get("organization") or "", endpoints)
        if endpoint and endpoint not in seen:
            seen.add(endpoint)
            out.append({"arena_name": row["model_name"], "endpoint": endpoint, "arena_rank": row["rank"], "organization": row.get("organization") or ""})
    return out


def fal_endpoints() -> list[dict]:
    """Every active fal image-to-video endpoint (fal pages at 100)."""
    out, cursor = [], ""
    while True:
        url = f"{FAL_API}/models?category=image-to-video&limit=100" + (f"&cursor={cursor}" if cursor else "")
        body = json.loads(_retry(lambda url=url: _fetch(url)))
        for model in body.get("models", []):
            meta = model.get("metadata") or {}
            if meta.get("status") == "active":
                out.append({"endpoint": model["endpoint_id"], "name": meta.get("display_name")})
        if not body.get("has_more"):
            return out
        cursor = body["next_cursor"]


def arena_rows() -> list[dict]:
    rows, offset = [], 0
    while True:
        body = json.loads(_retry(lambda offset=offset: _fetch(f"{ARENA_ROWS}&offset={offset}&length=100")))
        rows += [r["row"] for r in body.get("rows", [])]
        offset += 100
        if offset >= body.get("num_rows_total", 0):
            return rows


def candidates() -> list[dict]:
    """Discovered each run: no hand-kept name map."""
    return join(arena_rows(), fal_endpoints())


def with_kie(found: list[dict], results: dict) -> list[dict]:
    """The fal candidates plus each model's Kie offer worth measuring (``kie.candidates``), in
    arena order, fal before Kie for one model. A Kie read failure leaves Kie out this run."""
    try:
        extra = kie.candidates(found, results, seconds=items()["seconds"])
    except (urllib.error.URLError, OSError, http.client.HTTPException, json.JSONDecodeError, ValueError) as exc:
        print(f"warning: Kie offers skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
        return found
    return sorted([*found, *extra], key=lambda c: (c["arena_rank"], c.get("host", "fal") != "fal"))


def item_set_sha256(spec: dict) -> str:
    stills = [(s["id"], s["sha256"]) for s in spec["stills"]]
    lines = [(line["id"], line["direction"], line["line"]) for line in spec["lines"]]
    return hashlib.sha256(json.dumps([stills, lines, spec["seconds"]]).encode()).hexdigest()


def prompt_for(line: dict) -> str:
    return f'{line["direction"]} They say: "{line["line"]}"{SAFE_TAIL}'


def pick_resolution(enum: list) -> object:
    """The highest ``<n>p`` up to 1080p, compared in any case ("768P"), spelled as the schema
    spells it; else the schema's first option. The product's own rule (parity cases)."""
    lines = {v: int(str(v)[:-1]) for v in enum if str(v)[:-1].isdigit() and str(v)[-1] in "pP"}
    fits = [v for v, n in lines.items() if n <= 1080]  # noqa: PLR2004 - the 1080p ceiling
    return max(fits, key=lines.__getitem__) if fits else enum[0]


def shape_duration(duration: dict, seconds: float) -> dict:
    """The ``duration`` a schema allows for a clip of ``seconds``; the product's own rule.

    An enum takes its smallest length that covers the clip; a free length is raised to the
    schema's minimum and rounded UP to whole seconds unless the type is ``number``. A clip no
    allowed length covers is refused, so the board never scores a clip a product cannot send.
    """
    options = duration.get("enum") or next(
        (branch.get("enum") for branch in duration.get("anyOf", []) if branch.get("enum")), None
    )
    if options:
        allowed = [v for v in options if str(v).replace(".", "", 1).isdigit()]
        if not allowed:
            raise Refused(f"no_numeric_duration: {options}")
        longer = [v for v in allowed if float(v) >= seconds]
        if not longer:
            raise Refused("unsupported_duration")
        return {"duration": min(longer, key=float)}
    kind = duration.get("type")
    value = seconds if kind == "number" else math.ceil(seconds)
    if isinstance(minimum := duration.get("minimum"), int | float):
        value = max(value, minimum if kind == "number" else math.ceil(minimum))
    if isinstance(maximum := duration.get("maximum"), int | float) and value > maximum:
        raise Refused("unsupported_duration")
    return {"duration": str(int(value)) if kind == "string" else value}


def shape(props: dict, seconds: float, image_url: str, *, image_keys: tuple = _IMAGE_KEYS, audio_keys: tuple = _AUDIO_KEYS) -> dict:
    """The still, frame, resolution, duration and audio flags one input schema wants.

    The still under the first of ``image_keys`` the schema has (a list when it takes a list);
    9:16 (or auto/adaptive); ``pick_resolution``; ``shape_duration``; every audio flag on.
    Raises ``Refused`` when the endpoint cannot take a still, make a vertical clip or cover the
    clip's length.
    """
    image_key = next((key for key in image_keys if key in props), None)
    if image_key is None:
        raise Refused("no_image_input")
    takes_list = isinstance(props[image_key], dict) and props[image_key].get("type") == "array"
    out: dict = {image_key: [image_url] if takes_list else image_url}
    aspect = props.get("aspect_ratio")
    if isinstance(aspect, dict) and (enum := aspect.get("enum")):
        choice = next((value for value in _VERTICAL if value in enum), None)
        if choice is None:
            raise Refused("no_vertical")
        out["aspect_ratio"] = choice
    resolution = props.get("resolution")
    if isinstance(resolution, dict) and (enum := resolution.get("enum")):
        out["resolution"] = pick_resolution(enum)
    duration = props.get("duration")
    if isinstance(duration, dict):
        out |= shape_duration(duration, seconds)
    for key in audio_keys:
        if isinstance(props.get(key), dict) and props[key].get("type") == "boolean":
            out[key] = True
    return out


def fal_inputs(props: dict, seconds: float, image_url: str) -> dict:
    """The request body a product sends this fal endpoint, shaped from its own input schema.

    Exactly the product's own shaping (the shared
    ``tests/fixtures/media_shaping_parity.json`` cases hold both to it). Raises ``Refused``.
    """
    return shape(props, seconds, image_url)


def resolve_props(doc: dict) -> dict:
    """The request schema's properties, each with ``$ref``/``allOf`` resolved one level.

    The request schema is the ``*Input`` schema that takes a ``prompt``; a nested ``*Input``
    (a LoRA, a reference image) never matches.
    """
    schemas = doc.get("components", {}).get("schemas", {})
    props = next(
        (v.get("properties", {}) for k, v in schemas.items() if k.endswith("Input") and "prompt" in v.get("properties", {})),
        {},
    )

    def _one(prop: dict) -> dict:
        ref = prop.get("$ref") or next((p.get("$ref") for p in prop.get("allOf", []) if "$ref" in p), None)
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            return {**schemas.get(ref.rsplit("/", 1)[1], {}), **{k: v for k, v in prop.items() if k not in {"$ref", "allOf"}}}
        return prop

    return {name: _one(prop) if isinstance(prop, dict) else prop for name, prop in props.items()}


def model_inputs(endpoint: str) -> dict:
    return resolve_props(json.loads(_retry(lambda: _fetch(f"{FAL_OPENAPI}?endpoint_id={urllib.parse.quote(endpoint, safe='/')}"))))


def _fal_headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Key {key}", "Content-Type": "application/json"}


def upload(key: str, data: bytes, content_type: str, name: str) -> str:
    """Put bytes on fal's CDN; the file URL fal endpoints read."""
    body = json.dumps({"content_type": content_type, "file_name": name}).encode()
    target = json.loads(_retry(lambda: _fetch(FAL_STORAGE, headers=_fal_headers(key), data=body)))
    _retry(lambda: _fetch(target["upload_url"], headers={"Content-Type": content_type}, data=data, method="PUT"))
    return target["file_url"]


def _detail(exc: urllib.error.HTTPError) -> dict:
    try:
        detail = json.loads(exc.read() or b"{}").get("detail")
    except (json.JSONDecodeError, OSError, AttributeError):
        return {}
    return detail[0] if isinstance(detail, list) and detail and isinstance(detail[0], dict) else {}


def model_refusal(exc: urllib.error.HTTPError) -> str | None:
    """The refusal code when the MODEL declined a valid request, else None.

    Only two 422s are the model's: a content-policy refusal, and fal's "could not generate" for
    a well-formed prompt. A bad key, an empty balance, a schema mismatch in our own request or
    any other 4xx is ours, so it is an error (retried next run), never a published fail.
    """
    if exc.code != 422:
        return None
    detail = _detail(exc)
    kind = detail.get("type")
    if kind == "content_policy_violation":
        return f"http_422:{kind}"
    if kind == "invalid_request" and "could not generate" in str(detail.get("msg", "")).lower():
        return f"http_422:{kind}"
    return None


def new_task(seconds: float | None) -> dict:
    """One host task's bill line: ``{task_id, usd, seconds, wall_s, ok}``; the run fills it."""
    return {"task_id": None, "usd": None, "seconds": seconds, "wall_s": None, "ok": False}


def fal_run(key: str, endpoint: str, payload: dict, *, timeout: float = CLIP_TIMEOUT_SECONDS, task: dict | None = None) -> dict:
    """Submit to fal's queue, poll, and return the result JSON. ``Refused`` on a refusal.

    ``task`` (from ``new_task``) gets fal's request id once fal accepts the job, the wall time
    from submit to result, and ``ok`` when fal completed it; ``fill_bills`` adds the bill.
    """
    headers = _fal_headers(key)
    started = time.monotonic()
    try:
        submitted = json.loads(_submit(f"{FAL_QUEUE}/{endpoint}", headers, json.dumps(payload).encode()))
        if task is not None:
            task["task_id"] = submitted.get("request_id")
        deadline = None  # starts when fal starts the job: time queued behind other jobs is not the model's
        while True:
            status = json.loads(_retry(lambda: _fetch(submitted["status_url"], headers=headers)))
            state = status.get("status")
            if state == "COMPLETED":
                break
            if state not in {"IN_QUEUE", "IN_PROGRESS"}:
                raise RuntimeError(f"fal status {state}")  # an error: retried next run
            if state == "IN_PROGRESS" and deadline is None:
                deadline = time.monotonic() + timeout
            if deadline is not None and time.monotonic() > deadline:
                raise TimeoutError(f"{endpoint} ran past {timeout} s")
            time.sleep(POLL_SECONDS)
        result = json.loads(_retry(lambda: _fetch(submitted["response_url"], headers=headers)))
        if task is not None:
            task["ok"] = True
        return result
    except urllib.error.HTTPError as exc:
        code = model_refusal(exc)
        if code is not None:
            raise Refused(code) from exc
        raise
    finally:
        if task is not None:
            task["wall_s"] = round(time.monotonic() - started, 1)


def fal_bills(key: str, request_ids: list[str]) -> dict[str, float]:
    """What fal billed each request (the sum of its billing events' ``cost_total``), read with
    the key that ran it. A request fal has not billed yet, or any read failure, is absent."""
    out: dict[str, float] = {}
    for start in range(0, len(request_ids), 50):  # fal takes 1-50 ids per read
        query = urllib.parse.urlencode({"request_id": ",".join(request_ids[start:start + 50]), "limit": 10000})
        cursor = ""
        while True:
            url = f"{FAL_API}/models/billing-events?{query}" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else "")
            try:
                body = json.loads(_retry(lambda url=url: _fetch(url, headers=_fal_headers(key))))
            except (urllib.error.HTTPError, OSError, http.client.HTTPException, json.JSONDecodeError):
                break
            for event in body.get("billing_events") or []:
                rid, cost = event.get("request_id"), event.get("cost_total")
                if isinstance(rid, str) and isinstance(cost, int | float):
                    out[rid] = round(out.get(rid, 0.0) + float(cost), 6)
            following = body.get("next_cursor") or ""
            if not body.get("has_more") or not following or following == cursor:
                break  # a repeated cursor would read the same page forever
            cursor = following
    return out


def fill_bills(tasks: list[dict], fal_key: str, *, wait: float = BILL_WAIT_SECONDS) -> list[dict]:
    """Add fal's bill to every fal task that has a request id. fal bills a moment after the
    result, so a completed task's bill is read again for up to ``wait`` seconds; a task fal
    never bills (a failure, a refund) keeps ``usd: null``."""
    deadline = time.monotonic() + wait
    while True:
        missing = [t["task_id"] for t in tasks if t.get("task_id") and t.get("usd") is None and t.get("host", "fal") == "fal"]
        if missing:
            for task_id, usd in fal_bills(fal_key, missing).items():
                for task in tasks:
                    if task.get("task_id") == task_id:
                        task["usd"] = usd
        unbilled_ok = [t for t in tasks if t.get("ok") and t.get("usd") is None and t.get("host", "fal") == "fal"]
        if not unbilled_ok or time.monotonic() >= deadline:
            return tasks
        time.sleep(BILL_POLL_SECONDS)


def _submit(url: str, headers: dict[str, str], body: bytes) -> bytes:
    """One queue submit. Retried only on 429/503, which fal sends before accepting a job: a
    retry after a read timeout could queue (and pay for) the same job twice."""
    for attempt in range(RETRIES):
        try:
            return _fetch(url, headers=headers, data=body)
        except urllib.error.HTTPError as exc:
            if exc.code not in {429, 503} or attempt + 1 == RETRIES:
                raise
        time.sleep(2 ** (attempt + 1))
    raise AssertionError("unreachable")


def video_url(result: dict) -> str:
    video = result.get("video")
    url = video.get("url") if isinstance(video, dict) else None
    if not isinstance(url, str):
        raise Refused("no_video")
    return url


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", str(path)],
        capture_output=True, check=True, text=True,
    )
    info = json.loads(out.stdout)
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "audio": any(s.get("codec_type") == "audio" for s in info.get("streams", [])),
        "seconds": float((info.get("format") or {}).get("duration") or 0),
    }


def format_ok(info: dict) -> bool:
    return info["height"] > info["width"] > 0 and info["audio"] and info["seconds"] >= MIN_SECONDS


_WORD = re.compile(r"[a-z0-9']+")


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("’", "'"))


def wer(expected: str, heard: str) -> float:
    """Word error rate of ``heard`` against ``expected`` (substitutions, insertions, deletions)."""
    ref, hyp = words(expected), words(heard)
    if not ref:
        return 0.0 if not hyp else 1.0
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, row[0] = row[0], i
        for j, h in enumerate(hyp, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
    return row[-1] / len(ref)


def transcribe(key: str, url: str) -> str:
    result = fal_run(key, TRANSCRIBER, {"audio_url": url, "task": "transcribe", "language": "en"}, timeout=300)
    return str(result.get("text") or "")


def frames(path: Path, workdir: Path) -> list[bytes]:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vf", "fps=1,scale=360:-2", str(workdir / "f%02d.jpg")],
        check=True,
    )
    return [p.read_bytes() for p in sorted(workdir.glob("f*.jpg"))]


def still_preview(path: Path, workdir: Path) -> bytes:
    out = workdir / "still.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vf", "scale=360:-2", str(out)], check=True)
    return out.read_bytes()


def _data_url(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()


def judge(api_key: str, model: str, still: bytes, shots: list[bytes]) -> dict | None:
    """One judge's verdict on one clip, or None when it could not answer."""
    content = [{"type": "text", "text": JUDGE_PROMPT}] + [
        {"type": "image_url", "image_url": {"url": _data_url(image)}} for image in [still, *shots]
    ]
    body = json.dumps({
        "model": model,
        "max_tokens": 4000,
        "messages": [{"role": "user", "content": content}],
        "response_format": JUDGE_FORMAT,
        "provider": {"require_parameters": True},
        "reasoning": {"effort": JUDGE_EFFORT, "exclude": True},
    }).encode()
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        reply = json.loads(_retry(lambda: _fetch(f"{OPENROUTER}/chat/completions", headers=headers, data=body)))
        verdict = json.loads(((reply.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    except (urllib.error.HTTPError, OSError, http.client.HTTPException, json.JSONDecodeError, AttributeError, TypeError):
        return None
    if not isinstance(verdict.get("on_screen_text"), bool) or verdict.get("identity") not in {"same", "changed"}:
        return None
    return verdict


def panel(verdicts: list[dict | None]) -> dict | None:
    """Majority over the judges that answered; None below ``MIN_JUDGES``."""
    got = [v for v in verdicts if v is not None]
    if len(got) < MIN_JUDGES:
        return None
    text = sum(v["on_screen_text"] for v in got) * 2 > len(got)
    same = sum(v["identity"] == "same" for v in got) * 2 > len(got)
    return {"no_text": not text, "identity": same}


def check_clip(path: Path, still_path: Path, line: str, url: str, *, fal_key: str, api_key: str) -> dict:
    """Every check but ``delivered`` for one clip on disk. ``error`` when it could not be judged."""
    info = probe(path)
    heard = transcribe(fal_key, url) if info["audio"] else ""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shots, still = frames(path, work), still_preview(still_path, work)
    verdicts = [judge(api_key, model, still, shots) for model in JUDGES]
    agreed = panel(verdicts)
    error_rate = wer(line, heard)
    return {
        "format": format_ok(info),
        "line": error_rate <= MAX_WER,
        "no_text": None if agreed is None else agreed["no_text"],
        "identity": None if agreed is None else agreed["identity"],
        "transcript": heard,
        "wer": round(error_rate, 3),
        "judges_answered": sum(v is not None for v in verdicts),
        "verdicts": verdicts,
        "probe": info,
    }


def generate(host: str, endpoint: str, props: dict, prompt: str, still_url: str, seconds: float, task: dict, *, fal_key: str, kie_key: str = "", name: str = "") -> str:
    """One generation on ``host``: the shaped request, the run, the video URL. ``Refused``."""
    if host == "kie":
        payload = {"prompt": prompt, **kie.kie_inputs(props, seconds, still_url, hints=kie.hints(name))}
        task["seconds"] = _requested_seconds(payload, seconds)
        return kie.video_url(kie.run(kie_key, endpoint, payload, timeout=CLIP_TIMEOUT_SECONDS, task=task))
    payload = {"prompt": prompt, **fal_inputs(props, seconds, still_url)}
    task["seconds"] = _requested_seconds(payload, seconds)
    return video_url(fal_run(fal_key, endpoint, payload, task=task))


def _requested_seconds(payload: dict, seconds: float) -> float:
    try:
        return float(payload.get("duration") or seconds)
    except (TypeError, ValueError):
        return float(seconds)


def score_clip(endpoint: str, props: dict, still: dict, line: dict, still_url: str, seconds: float, *, fal_key: str, api_key: str, host: str = "fal", kie_key: str = "", name: str = "") -> dict:
    clip = {"still_id": still["id"], "line_id": line["id"]}
    task = clip["task"] = {**new_task(seconds), "host": host}
    started = time.monotonic()
    try:
        url = generate(host, endpoint, props, prompt_for(line), still_url, seconds, task, fal_key=fal_key, kie_key=kie_key, name=name)
        clip["video_seconds"] = task["seconds"]  # replaced by the probe below
    except Refused as exc:
        return {**clip, "delivered": False, "passed": False, "code": str(exc), "error": False}
    except Exception as exc:  # noqa: BLE001 - transport trouble is an error, retried next run
        return {**clip, "passed": False, "error": True, "code": type(exc).__name__}
    clip["seconds_to_video"] = round(time.monotonic() - started, 1)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clip.mp4"
            path.write_bytes(_retry(lambda: _fetch(url)))
            checks = check_clip(path, HERE / still["file"], line["line"], url, fal_key=fal_key, api_key=api_key)
    except Exception as exc:  # noqa: BLE001
        return {**clip, "delivered": True, "passed": False, "error": True, "code": type(exc).__name__}
    # A format or line failure fails the clip whatever the panel says; only a clip that could
    # still pass is an error when the panel could not decide.
    decided_fail = not (checks["format"] and checks["line"])
    undecided = checks["no_text"] is None and not decided_fail
    passed = not decided_fail and not undecided and bool(checks["no_text"] and checks["identity"])
    clip["video_seconds"] = (checks.get("probe") or {}).get("seconds") or clip["video_seconds"]
    task["seconds"] = round(clip["video_seconds"], 3)
    return {**clip, "delivered": True, **checks, "passed": passed, "error": undecided}


def summarize(endpoint: str, arena_name: str, clips: list[dict], price: dict | None, *, host: str = "fal") -> dict:
    judged = [c for c in clips if not c["error"]]
    errors = len(clips) - len(judged)
    passed = sum(c["passed"] for c in judged)
    seconds = [c["seconds_to_video"] for c in clips if "seconds_to_video" in c]
    return {
        "model": arena_name,
        "host": host,
        "endpoint": endpoint,
        "score": round(passed / len(judged), 4) if judged else 0.0,
        "clips": len(clips),
        "passed": passed,
        "errors": errors,
        "excluded": errors > MAX_ERRORS,
        "check_passes": {
            name: sum(c.get(name) is True for c in judged) for name in CHECKS
        },
        "refusals": sorted({c["code"] for c in judged if not c.get("delivered", True)}),
        "seconds_to_video_p50": round(statistics.median(seconds), 1) if seconds else None,
        "list_price": price,
        "scored_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "clip_results": [
            {k: c.get(k) for k in ("still_id", "line_id", "passed", "error", "code", *CHECKS, "wer", "transcript")}
            for c in clips
        ],
    }


def list_price(fal_key: str, endpoint: str) -> dict | None:
    try:
        body = json.loads(_retry(lambda: _fetch(
            f"{FAL_API}/models/pricing?endpoint_id={urllib.parse.quote(endpoint, safe='/')}", headers=_fal_headers(fal_key)
        )))
    except (urllib.error.HTTPError, OSError, json.JSONDecodeError):
        return None
    row = next(iter(body.get("prices") or []), None)
    return {k: row.get(k) for k in ("unit_price", "unit", "currency")} if row else None


def score_model(candidate: dict, still_urls: dict[str, str], *, fal_key: str, api_key: str, concurrency: int, kie_key: str = "") -> dict:
    spec = items()
    host = candidate.get("host", "fal")
    props = kie.input_schema(candidate["endpoint"]) if host == "kie" else model_inputs(candidate["endpoint"])
    if props is None:
        raise RuntimeError(f"no input schema for {candidate['endpoint']} on {host}")
    jobs = [(still, line) for still in spec["stills"] for line in spec["lines"]]
    with concurrent.futures.ThreadPoolExecutor(max(1, concurrency)) as pool:
        clips = list(pool.map(
            lambda job: score_clip(candidate["endpoint"], props, job[0], job[1], still_urls[job[0]["id"]], spec["seconds"], fal_key=fal_key, api_key=api_key, host=host, kie_key=kie_key, name=candidate["arena_name"]),
            jobs,
        ))
    price = kie.list_price(candidate) if host == "kie" else list_price(fal_key, candidate["endpoint"])
    row = summarize(candidate["endpoint"], candidate["arena_name"], clips, price, host=host)
    return {**row, "arena_rank": candidate.get("arena_rank"), **row_billing([c["task"] for c in clips if "task" in c], fal_key)}


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


TASK_FIELDS = ("task_id", "usd", "seconds", "wall_s", "ok")


def billing(tasks: list[dict], fal_key: str) -> dict:
    """The row's bills, one line per task a host accepted: ``{task_id, usd, seconds, wall_s,
    ok}``. Each bill is the host's own charge for that task (fal's billing events read by
    request id; Kie's ``creditsConsumed``), so a price is never inferred from a time window.
    ``billed_at`` dates the bills for renewal."""
    accepted = [t for t in tasks if t.get("task_id")]
    fill_bills(accepted, fal_key)
    return {"tasks": [{k: t.get(k) for k in TASK_FIELDS} for t in accepted], "billed_at": _now()}


def row_billing(tasks: list[dict], fal_key: str) -> dict:
    """``{"billing": ...}`` for a row, or ``{}`` when no host accepted any of its tasks (every
    clip refused or failed before submit): no bill is not an empty bill."""
    accepted = [t for t in tasks if t.get("task_id")]
    return {"billing": billing(accepted, fal_key)} if accepted else {}


def clip_usd(row: dict) -> float | None:
    """A row's measured price per delivered clip: the mean of its billed successful tasks."""
    bills = [t["usd"] for t in (row.get("billing") or {}).get("tasks", []) if t.get("ok") and t.get("usd") is not None]
    return round(sum(bills) / len(bills), 6) if bills else None


def empty_results() -> dict:
    spec = items()
    return {
        "object": "evalrank_stylised_clip_board",
        "schema_version": "1",
        "harness_version": HARNESS_VERSION,
        "metric": "clip_pass_rate",
        "metric_direction": "higher",
        "prompt_sha256": PROMPT_SHA256,
        "item_set_sha256": item_set_sha256(spec),
        "transcriber": TRANSCRIBER,
        "max_wer": MAX_WER,
        "judges": list(JUDGES),
        "judge_effort": JUDGE_EFFORT,
        "datasets": [{
            "dataset_id": "evalrank-stylised-clip",
            "url": "boards/stylised-clip/items.json",
            "sha256": hashlib.sha256(ITEMS.read_bytes()).hexdigest(),
            "license": spec["license"],
            "attribution": spec["attribution"],
            "items": len(spec["stills"]) * len(spec["lines"]),
        }],
        "updated_at": None,
        "models": [],
    }


IDENTITY = ("prompt_sha256", "item_set_sha256", "harness_version", "judges", "judge_effort", "transcriber", "max_wer")


def load_results(path: Path) -> dict:
    fresh = empty_results()
    if not path.exists():
        return fresh
    current = json.loads(path.read_text(encoding="utf-8"))
    same = all(current.get(key) == fresh[key] for key in IDENTITY)
    return current if same else fresh  # a changed prompt, item set, harness or panel starts a new board


def row_key(row: dict) -> str:
    """A row's identity: the fal endpoint, or ``<host>:<endpoint>`` on another host. The same
    model on two hosts is two rows with the same ``model`` and different ``host``."""
    host = row.get("host", "fal")
    return row["endpoint"] if host == "fal" else f"{host}:{row['endpoint']}"


def passers(results: dict, candidates: list[dict]) -> list[dict]:
    """Rows a pick could come from, best arena rank first (undiscovered rows drop out)."""
    rank = {row_key(c): (c["arena_rank"], c.get("host", "fal") != "fal") for c in candidates}
    rows = [r for r in results["models"] if not r["excluded"] and r["score"] >= PASS_BAR and row_key(r) in rank]
    return sorted(rows, key=lambda r: rank[row_key(r)])


def pick(results: dict, candidates: list[dict], wanted: set[str], *, rescore: bool, max_models: int = 0) -> list[dict]:
    """Visit candidates in discovery order. Only task measurements can rule out a challenger."""
    rows = {row_key(row): row for row in results["models"]}
    todo = []
    for candidate in candidates:
        key = row_key(candidate)
        if wanted and key not in wanted:
            continue
        row = rows.get(key)
        if not (wanted or rescore) and (
            (row and not row["excluded"]) or attempts(results, row or candidate) > MAX_ATTEMPTS
        ):
            continue
        todo.append(candidate)
        if len(todo) == max_models:
            break
    return todo


def _billed(row: dict) -> datetime | None:
    """When the row's price was last measured: its bills' date, when one succeeded and billed."""
    bill = row.get("billing") or {}
    if not bill.get("billed_at") or clip_usd(row) is None:
        return None
    return datetime.strptime(bill["billed_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def renewal_rows(ranked: list[dict], *, now: datetime, leader_only: bool = False, endpoint: str = "") -> list[dict]:
    """Prioritize the named passing endpoint, or default to the board leader."""
    if endpoint:
        ranked = [row for row in ranked if row["endpoint"] == endpoint or row_key(row) == endpoint]
    due = []
    for index, row in enumerate(ranked[:1] if leader_only else ranked):
        billed = _billed(row)
        if billed is not None:
            deadline = billed + PRICE_LIFETIME
            if index == 0:
                deadline -= RENEWAL_LEAD
            if now < deadline:
                continue
        due.append(row)
    return due


def due_for_price(results: dict, candidates: list[dict], *, now: datetime, leader_only: bool = False, endpoint: str = "") -> list[dict]:
    return renewal_rows(passers(results, candidates), now=now, leader_only=leader_only, endpoint=endpoint)


def reprice_row(row: dict, still_url: str, *, fal_key: str, kie_key: str = "") -> dict:
    """One clip (the first still and line) on the row's host: a fresh bill."""
    spec = items()
    host = row.get("host", "fal")
    props = kie.input_schema(row["endpoint"]) if host == "kie" else model_inputs(row["endpoint"])
    if props is None:
        raise RuntimeError(f"no input schema for {row['endpoint']} on {host}")
    task = {**new_task(spec["seconds"]), "host": host}
    try:
        url = generate(host, row["endpoint"], props, prompt_for(spec["lines"][0]), still_url, spec["seconds"], task, fal_key=fal_key, kie_key=kie_key, name=row.get("model", ""))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clip.mp4"
            path.write_bytes(_retry(lambda: _fetch(url)))
            task["seconds"] = round(probe(path)["seconds"] or task["seconds"], 3)
    finally:
        bill = billing([task], fal_key)
    if clip_usd({"billing": bill}) is None:
        raise RuntimeError(f"{row['endpoint']}: the renewal clip was not billed")
    return {**row, "billing": bill}


def attempts(results: dict, row: dict) -> int:
    """Next attempt number for an existing row or a candidate without a measurement."""
    excluded = row.get("attempts", 1) if row.get("excluded") else 0
    return excluded + results.get("failed_attempts", {}).get(row_key(row), 0) + 1


def merge(results: dict, rows: list[dict]) -> dict:
    by_key = {row_key(row): row for row in results["models"]}
    by_key.update({row_key(row): row for row in rows})
    results["models"] = [by_key[key] for key in sorted(by_key)]
    results["updated_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return results


def save(results: dict, path: Path) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def score_candidates(results: dict, todo: list[dict], path: Path, workers: int, score: Callable[[dict], dict]) -> int:
    """Score in parallel, checkpoint each outcome serially. Only measurements update board freshness."""
    failed = False
    prior = {row_key(row): row for row in results["models"]}
    with concurrent.futures.ThreadPoolExecutor(max(1, workers)) as pool:
        jobs = {pool.submit(score, candidate): candidate for candidate in todo}
        for job in concurrent.futures.as_completed(jobs):
            candidate = jobs[job]
            key = row_key(candidate)
            try:
                row = job.result()
            except Exception as exc:  # noqa: BLE001 - finish other models before failing the run
                failed = True
                failures = results.setdefault("failed_attempts", {})
                failures[key] = failures.get(key, 0) + 1
                print(f"{key}: scoring failed ({type(exc).__name__}: {exc})", file=sys.stderr)
            else:
                row["attempts"] = attempts(results, prior.get(key, candidate))
                results.get("failed_attempts", {}).pop(key, None)
                merge(results, [row])
                print(f"{key}: score={row['score']} excluded={row['excluded']}", file=sys.stderr)
            save(results, path)
    return int(failed)


def calibrate(sample: list[dict], *, fal_key: str, api_key: str) -> dict:
    """Run the post-generation checks on labelled local clips and report agreement per check.

    Rows: ``{"video": path, "still": id, "line": id, "line_text": optional override, "labels":
    {check: bool}}``.
    A row without a URL is uploaded first (whisper reads a URL).
    """
    spec = items()
    stills = {s["id"]: s for s in spec["stills"]}
    lines = {line["id"]: line for line in spec["lines"]}
    def _check(row: dict) -> tuple[dict, dict]:
        path = Path(row["video"])
        url = row.get("url") or upload(fal_key, path.read_bytes(), "video/mp4", path.name)
        line = row.get("line_text") or lines[row["line"]]["line"]
        return row, check_clip(path, HERE / stills[row["still"]]["file"], line, url, fal_key=fal_key, api_key=api_key)

    tally: dict[str, dict[str, int]] = {}
    rows = []
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for row, got in pool.map(_check, sample):
            for name, want in row["labels"].items():
                t = tally.setdefault(name, {"agree": 0, "disagree": 0, "undecided": 0})
                t["undecided" if got.get(name) is None else ("agree" if got[name] == want else "disagree")] += 1
            rows.append({"video": Path(row["video"]).name, "labels": row["labels"], "got": {k: got.get(k) for k in row["labels"]}, "transcript": got["transcript"], "verdicts": got["verdicts"]})
    return {"per_check": tally, "rows": rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--results", type=Path, required=True)
    run.add_argument("--models", default="", help="comma-separated fal endpoints (``kie:<model>`` for Kie); default: every unscored candidate")
    run.add_argument("--rescore", action="store_true")
    run.add_argument("--max-models", type=int, default=0, help="score at most this many models (the weekly cost cap)")
    run.add_argument("--keep-board", action="store_true", help="refuse instead of starting a new board when the prompt, items or panel changed")
    run.add_argument("--concurrency", type=int, default=8, help="clips in flight per model")
    run.add_argument("--workers", type=int, default=2, help="models scored in parallel")
    cal = sub.add_parser("calibrate")
    cal.add_argument("--sample", type=Path, required=True)
    sub.add_parser("candidates")
    rep = sub.add_parser("reprice", help="re-measure passers' prices with one clip each")
    rep.add_argument("--results", type=Path, required=True)
    rep.add_argument("--endpoint", default="", help="renew only this passing endpoint (``kie:<model>`` for Kie) when due")
    rep.add_argument("--leader-only", action="store_true", help="only renew the best passer if due")
    rep.add_argument("--max-models", type=int, default=1, help="0 = every passer that is due")
    args = parser.parse_args(argv)

    if args.command == "candidates":
        for row in candidates():
            print(f"{row['arena_rank']}\t{row['endpoint']}\t{row['arena_name']}")
        return 0

    fal_key = os.environ.get("FAL_API_KEY", "")
    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    if not fal_key or not api_key:
        print("error: FAL_API_KEY and OPENROUTER_API_KEY must both be set", file=sys.stderr)
        return 2
    if args.command == "calibrate":
        sample = [json.loads(line) for line in args.sample.read_text(encoding="utf-8").splitlines() if line.strip()]
        print(json.dumps(calibrate(sample, fal_key=fal_key, api_key=api_key), indent=2))
        return 0

    for still in items()["stills"]:
        if hashlib.sha256((HERE / still["file"]).read_bytes()).hexdigest() != still["sha256"]:
            print(f"error: {still['file']} does not match its pinned sha256", file=sys.stderr)
            return 2
    results = load_results(args.results)
    kie_key = os.environ.get("KIE_API_KEY", "")
    found = candidates()
    if kie_key:
        found = with_kie(found, results)
    else:
        print("warning: KIE_API_KEY is not set; Kie offers are not measured", file=sys.stderr)
    if args.command == "reprice":
        due = due_for_price(results, found, now=datetime.now(UTC), leader_only=args.leader_only, endpoint=args.endpoint)
        due = due[: args.max_models] if args.max_models else due
        if not due:
            print("no prices due", file=sys.stderr)
            return 0
        first = items()["stills"][0]
        still_url = upload(fal_key, (HERE / first["file"]).read_bytes(), first["content_type"], Path(first["file"]).name)
        failed = False
        for row in due:
            try:
                merge(results, [reprice_row(row, still_url, fal_key=fal_key, kie_key=kie_key)])
            except Exception as exc:  # noqa: BLE001 - one model's failure never stops the run
                failed = True
                print(f"{row_key(row)}: reprice failed ({type(exc).__name__}: {exc})", file=sys.stderr)
                continue
            save(results, args.results)
            print(f"{row_key(row)}: repriced", file=sys.stderr)
        return int(failed)
    if args.keep_board and args.results.exists() and not results["models"] and json.loads(args.results.read_text(encoding="utf-8"))["models"]:
        print("error: the board's prompt, items or panel changed; rescoring every model is a manual run", file=sys.stderr)
        return 3
    wanted = {name for name in args.models.split(",") if name}
    todo = pick(results, found, wanted, rescore=args.rescore, max_models=args.max_models)
    if not todo:
        print("no candidates to score", file=sys.stderr)
        return 0
    still_urls = {
        s["id"]: upload(fal_key, (HERE / s["file"]).read_bytes(), s["content_type"], Path(s["file"]).name)
        for s in items()["stills"]
    }

    def score(candidate: dict) -> dict:
        return score_model(candidate, still_urls, fal_key=fal_key, api_key=api_key, concurrency=args.concurrency, kie_key=kie_key)

    return score_candidates(results, todo, args.results, args.workers, score)


kie = _load_kie()


if __name__ == "__main__":
    raise SystemExit(main())

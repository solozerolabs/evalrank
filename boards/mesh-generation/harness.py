#!/usr/bin/env python3
"""EvalRank mesh-generation board: one product photo becomes a textured 3D model (a GLB).

Every candidate fal endpoint turns 10 product photos (a bottle, a box, a shoe, a mug, a tote bag,
a jar, a phone case, a plant pot, a candle and a soft toy; sha256-pinned in ``items.json``) into
10 GLB files. The request is shaped from the endpoint's own fal input schema exactly as a product
sends it (``mesh_inputs``: about ``FACES`` faces, PBR off, textured, the safety checker on).

Each delivered GLB is rendered headlessly from 4 sides (``VIEWS``) by ``render.mjs`` (three.js
toon shading in a small studio, the look a product explainer gives it), and a three-vendor
vision panel compares the renders with the photo and scores, 0-2 each:

* shape: the silhouette and parts match the product from every side;
* legibility: the printed label (``items.json`` names its text) reads clearly and correctly;
* scale: the proportions match the product.

The panel's score per criterion is the median over the judges that answered (at least 2). A
refusal, a failed generation or a file that is not a GLB scores 0. The board metric is
``mesh_score``: the mean over judged twins of ``(shape + legibility + scale) / 6``. A unit
interval, higher is better; ``pass_rate`` (judged twins with a 2 on shape AND legibility) is
published beside it.

Candidates are discovered every run with no hand list: every active fal image-to-3d endpoint
with a commercial license whose input schema takes one image, a polycount input and a safety
checker (no Tencent open-weight family, no multi-view endpoint).

Usage (stdlib + ffmpeg + node with ``npm ci`` here; needs FAL_API_KEY and OPENROUTER_API_KEY)::

    python3 harness.py run --results results.json              # score every unscored candidate
    python3 harness.py run --results results.json --models tripo3d/h3.5/image-to-3d
    python3 harness.py candidates                              # the discovered endpoints
    python3 harness.py calibrate --glbs <dir>                  # judge GLBs already made (<endpoint with __>/<photo>.glb)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
# ponytail: the fal queue, upload and OpenRouter plumbing and the judge panel are the
# stylised-clip board's, loaded by path; its harness version is part of this board's identity.
_SPEC = importlib.util.spec_from_file_location("_stylised_clip_harness", HERE.parent / "stylised-clip" / "harness.py")
clip = importlib.util.module_from_spec(_SPEC)
sys.modules.setdefault("_stylised_clip_harness", clip)
_SPEC.loader.exec_module(clip)
Refused = clip.Refused

HARNESS_VERSION = f"1+clip{clip.HARNESS_VERSION}"
ITEMS = HERE / "items.json"
RENDERER = (HERE / "render.mjs", HERE / "render.html", HERE / "package-lock.json")
CATEGORY = "image-to-3d"
JUDGES = clip.JUDGES
JUDGE_EFFORT = clip.JUDGE_EFFORT
MAX_ERRORS = 1
MAX_ATTEMPTS = 3
PASS_BAR = 0.7  # 7 of 10 twins with a 2 on shape and legibility: the owner's kill criterion
REPRICE_DAYS = 28
TWIN_TIMEOUT_SECONDS = 1200  # the slowest pool endpoint's median is ~450 s
RENDER_TIMEOUT_SECONDS = 180
FACES = 50_000
VIEWS = (
    {"id": "side_0", "yaw": 0, "pitch": 15},
    {"id": "side_90", "yaw": 90, "pitch": 15},
    {"id": "side_180", "yaw": 180, "pitch": 15},
    {"id": "side_270", "yaw": 270, "pitch": 15},
)
IMAGE_KEYS = ("image_url", "input_image_url")
IMAGE_LISTS = ("image_urls", "input_image_urls")
FACE_KEYS = ("face_count", "face_limit", "target_polycount", "decimation_target")
OUTPUTS = ("model_glb", "model_mesh", "model")
_TRIANGLES = re.compile(r"^(\d+)([KM]) Triangle$")
CRITERIA = ("shape", "legibility", "scale")
CHECKS = ("delivered", "glb", *CRITERIA)

JUDGE_PROMPT = (
    "You are checking a 3D model a generator made from one product photo. The first image is the"
    " photo. The next four are renders of the 3D model from four sides, a quarter turn apart, in"
    " flat cartoon (toon) shading on a plain studio background: ignore the lighting, the shading"
    " style and which side faces the camera first; judge the geometry and the printed surface.\n"
    "The product: {product}\n"
    "Score each criterion 0, 1 or 2.\n"
    "1. shape: 2 if the model has the product's silhouette and parts from every side (nothing"
    " missing, melted or merged, a plausible back); 1 if it is recognisably the product but with"
    " visible defects (a warped side, a lumpy back, a lost handle or lid); 0 if it is the wrong"
    " shape, broken, flat or not the product.\n"
    "2. legibility: {legibility}\n"
    "3. scale: 2 if the proportions (height to width to depth) match the product in the photo; 1 if"
    " noticeably stretched or squashed; 0 if badly wrong (a flat card for a box, a vase for a mug).\n"
    "Reply with the JSON object only."
)
LEGIBILITY_TEXT = (
    "the product's printed text is \"{label}\". First copy into text_read, letter by letter, what"
    " the best render actually shows (not what the photo says). 2 only if every letter of"
    " \"{label}\" is there, in order, spelt exactly and sharp enough to read without guessing; 1 if"
    " it is partly readable but any letter is missing, extra, misspelt, doubled, mirrored or blurred"
    " into its neighbours; 0 if it is missing, letter-like squiggles or a different word. When unsure"
    " between two scores, give the lower."
)
LEGIBILITY_PRINT = (
    "the product has no printed text (leave text_read empty): judge its surface colours, print and"
    " pattern detail instead. 2 only if they match the photo in place and detail; 1 if they are there"
    " but smeared, simplified, shifted or partly wrong; 0 if they are lost or wrong. When unsure"
    " between two scores, give the lower."
)
JUDGE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "mesh_check",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "text_read": {"type": "string"},
                **{name: {"type": "integer", "enum": [0, 1, 2]} for name in CRITERIA},
                "notes": {"type": "string"},
            },
            "required": ["text_read", *CRITERIA, "notes"],
            "additionalProperties": False,
        },
    },
}


def _renderer_sha256() -> str:
    return hashlib.sha256(b"".join(path.read_bytes() for path in RENDERER)).hexdigest()


PROMPT_SHA256 = hashlib.sha256(
    json.dumps([JUDGE_PROMPT, LEGIBILITY_TEXT, LEGIBILITY_PRINT, JUDGE_FORMAT, VIEWS, FACES, _renderer_sha256()]).encode()
).hexdigest()


def items() -> dict:
    return json.loads(ITEMS.read_text(encoding="utf-8"))


def item_set_sha256(spec: dict) -> str:
    return hashlib.sha256(json.dumps([(p["id"], p["sha256"], p["product"], p["label"]) for p in spec["photos"]]).encode()).hexdigest()


# --- candidates (a product's pool rule) -------------------------------------------------------


def request_props(doc: dict) -> dict:
    """The request schema's properties: the ``*Input`` that takes a prompt, else the first
    ``*Input`` (an image-to-3d request has no prompt), each ``$ref``/``allOf`` resolved one level."""
    schemas = doc.get("components", {}).get("schemas", {})
    inputs = [v.get("properties", {}) for k, v in schemas.items() if k.endswith("Input")]
    props = next((p for p in inputs if "prompt" in p), inputs[0] if inputs else {})

    def _one(prop: object) -> object:
        if not isinstance(prop, dict):
            return prop
        branches = [p for p in prop.get("allOf", []) if isinstance(p, dict)]
        ref = prop.get("$ref") or next((p["$ref"] for p in branches if "$ref" in p), None)
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            return {**schemas.get(ref.rsplit("/", 1)[1], {}), **{k: v for k, v in prop.items() if k not in {"$ref", "allOf"}}}
        return prop

    return {name: _one(prop) for name, prop in props.items()}


def model_inputs(endpoint: str) -> dict:
    url = f"{clip.FAL_OPENAPI}?endpoint_id={urllib.parse.quote(endpoint, safe='/')}"
    return request_props(json.loads(clip._retry(lambda: clip._fetch(url))))


def _bounds(prop: dict) -> tuple[int | None, int | None]:
    """An integer input's minimum and maximum, read through an ``anyOf`` with null."""
    for branch in (prop, *prop.get("anyOf", [])):
        if isinstance(branch, dict) and branch.get("type") == "integer":
            return branch.get("minimum"), branch.get("maximum")
    return prop.get("minimum"), prop.get("maximum")


def polycount(props: dict) -> tuple[str, object, int]:
    """``(input, value, faces)`` nearest ``FACES`` that the schema allows."""
    key = next((k for k in FACE_KEYS if k in props), None)
    if key is not None:
        low, high = _bounds(props[key])
        faces = max(low or 0, min(high or FACES, FACES))
        return key, faces, faces
    options = (props.get("quality_mesh_option") or {}).get("enum") or []
    sizes = {o: int(m[1]) * (1000 if m[2] == "K" else 1_000_000) for o in options if (m := _TRIANGLES.match(str(o)))}
    if not sizes:
        raise Refused("no_polycount_input")
    best = min(sizes, key=lambda o: abs(sizes[o] - FACES))
    return "quality_mesh_option", best, sizes[best]


def mesh_inputs(props: dict, image_url: str) -> dict:
    """The request a product sends this endpoint for one twin of ``image_url``.

    Raises ``Refused`` for an endpoint that cannot make one: no safety checker, no single-image
    input or no polycount input.
    """
    if "enable_safety_checker" not in props:
        raise Refused("no_safety_checker")
    out: dict = {"enable_safety_checker": True}
    if key := next((k for k in IMAGE_KEYS if k in props), None):
        out[key] = image_url
    elif key := next((k for k in IMAGE_LISTS if k in props), None):
        out[key] = [image_url]
    else:
        raise Refused("no_image_input")
    face_key, value, _faces = polycount(props)
    out[face_key] = value
    for flag in ("enable_pbr", "pbr"):
        if flag in props:
            out[flag] = False
    for flag in ("texture", "should_texture", "enable_texture"):
        if flag in props:
            out[flag] = True
    if "PBR" in ((props.get("material") or {}).get("enum") or []):
        out["material"] = "PBR"  # Rodin's "Shaded" keeps colour in emissiveTexture over black
    for fmt in ("geometry_file_format", "export_format"):
        if "glb" in ((props.get(fmt) or {}).get("enum") or []):
            out[fmt] = "glb"
    return out


def in_pool(entry: dict, props: dict) -> bool:
    """Commercial, not a Tencent family (territory-bound outputs), one photo in (no multi-view
    endpoint), and a request ``mesh_inputs`` can shape."""
    endpoint = entry["endpoint"]
    if entry.get("license") != "commercial" or "hunyuan" in endpoint or "multi" in endpoint:
        return False
    try:
        mesh_inputs(props, "probe")
    except Refused:
        return False
    return True


def fal_endpoints() -> list[dict]:
    """Every active fal image-to-3d endpoint with its license (fal pages at 100)."""
    out, cursor = [], ""
    while True:
        url = f"{clip.FAL_API}/models?category={CATEGORY}&limit=100" + (f"&cursor={cursor}" if cursor else "")
        body = json.loads(clip._retry(lambda url=url: clip._fetch(url)))
        for model in body.get("models", []):
            meta = model.get("metadata") or {}
            if meta.get("status") == "active":
                out.append({"endpoint": model["endpoint_id"], "name": meta.get("display_name") or model["endpoint_id"], "license": meta.get("license_type") or ""})
        if not body.get("has_more"):
            return out
        cursor = body["next_cursor"]


def candidates() -> list[dict]:
    """The pool: every active fal image-to-3d endpoint ``in_pool`` admits."""
    endpoints = fal_endpoints()
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        props = list(pool.map(lambda row: _props_or_none(row["endpoint"]), endpoints))
    return sorted(
        ({"endpoint": row["endpoint"], "name": row["name"]} for row, p in zip(endpoints, props, strict=True) if p is not None and in_pool(row, p)),
        key=lambda row: row["endpoint"],
    )


def _props_or_none(endpoint: str) -> dict | None:
    try:
        return model_inputs(endpoint)
    except (urllib.error.HTTPError, OSError, json.JSONDecodeError):
        return None


# --- one twin ---------------------------------------------------------------------------------


def is_glb(body: bytes) -> bool:
    """A binary glTF 2.0 file: magic ``glTF``, version 2."""
    return len(body) >= 12 and body[:4] == b"glTF" and int.from_bytes(body[4:8], "little") == 2  # noqa: PLR2004


def glb_url(result: dict) -> str:
    field = next((f for f in OUTPUTS if isinstance(result.get(f), dict)), None)
    url = (result.get(field) or {}).get("url") if field else None
    if not isinstance(url, str):
        raise RuntimeError("fal returned no model file")
    return url


def render(glb: Path, workdir: Path) -> list[bytes]:
    """The 4 views of one GLB as JPEG bytes, in ``VIEWS`` order."""
    subprocess.run(
        ["node", str(HERE / "render.mjs"), str(glb), str(workdir), json.dumps(list(VIEWS))],
        check=True, capture_output=True, timeout=RENDER_TIMEOUT_SECONDS,
    )
    return [(workdir / f"{view['id']}.jpg").read_bytes() for view in VIEWS]


def prompt_for(photo: dict) -> str:
    legibility = LEGIBILITY_TEXT.format(label=photo["label"]) if photo["label"] else LEGIBILITY_PRINT
    return JUDGE_PROMPT.format(product=photo["product"], legibility=legibility)


def judge(api_key: str, model: str, photo: dict, still: bytes, shots: list[bytes]) -> dict | None:
    """One judge's scores for one twin, or None when it could not answer."""
    content: list[dict] = [{"type": "text", "text": prompt_for(photo)}, {"type": "text", "text": "product photo"}, {"type": "image_url", "image_url": {"url": clip._data_url(still)}}]
    for view, image in zip(VIEWS, shots, strict=True):
        content += [{"type": "text", "text": f"render, turned {view['yaw']} degrees"}, {"type": "image_url", "image_url": {"url": clip._data_url(image)}}]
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
        reply = json.loads(clip._retry(lambda: clip._fetch(f"{clip.OPENROUTER}/chat/completions", headers=headers, data=body)))
        verdict = json.loads(((reply.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    except (urllib.error.HTTPError, OSError, json.JSONDecodeError, AttributeError, TypeError, ValueError):
        return None
    if not isinstance(verdict, dict) or any(verdict.get(name) not in {0, 1, 2} or isinstance(verdict.get(name), bool) for name in CRITERIA):
        return None
    return verdict


def panel(verdicts: list[dict | None]) -> dict | None:
    """The median per criterion over the judges that answered; None below two answers."""
    got = [v for v in verdicts if v is not None]
    if len(got) < clip.MIN_JUDGES:
        return None
    return {name: statistics.median(v[name] for v in got) for name in CRITERIA}


def twin_points(scores: dict) -> float:
    return sum(scores[name] for name in CRITERIA) / (2 * len(CRITERIA))


def passed(scores: dict) -> bool:
    return scores["shape"] == 2 and scores["legibility"] == 2  # noqa: PLR2004


def check_twin(glb: Path, photo: dict, *, api_key: str) -> dict:
    """Render one GLB on disk and put it to the panel."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shots, still = render(glb, work), clip.still_preview(HERE / photo["file"], work)
    verdicts = [judge(api_key, model, photo, still, shots) for model in JUDGES]
    agreed = panel(verdicts)
    return {
        **({name: None for name in CRITERIA} if agreed is None else agreed),
        "judges_answered": sum(v is not None for v in verdicts),
        "verdicts": verdicts,
    }


def judged(out: dict, checks: dict) -> dict:
    """A delivered GLB's result from its panel checks (an unanswered panel is an error)."""
    if checks["shape"] is None:
        return {**out, **checks, "passed": False, "error": True, "code": "panel_unanswered"}
    return {**out, **checks, "points": round(twin_points(checks), 4), "passed": passed(checks), "error": False}


def score_twin(endpoint: str, props: dict, photo: dict, urls: dict, *, fal_key: str, api_key: str, keep: Path | None) -> dict:
    out = {"photo_id": photo["id"]}
    started = time.monotonic()
    try:
        result = clip.fal_run(fal_key, endpoint, mesh_inputs(props, urls[photo["id"]]), timeout=TWIN_TIMEOUT_SECONDS)
        body = clip._retry(lambda: clip._fetch(glb_url(result)))
    except Refused as exc:
        return {**out, "delivered": False, "glb": False, "points": 0.0, "passed": False, "code": str(exc), "error": False}
    except Exception as exc:  # noqa: BLE001 - transport trouble is an error, retried next run
        return {**out, "passed": False, "error": True, "code": type(exc).__name__}
    out["seconds_to_glb"] = round(time.monotonic() - started, 1)
    if not is_glb(body):
        return {**out, "delivered": True, "glb": False, "points": 0.0, "passed": False, "code": "not_a_glb", "error": False}
    out |= {"delivered": True, "glb": True, "bytes": len(body)}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "twin.glb"
            path.write_bytes(body)
            if keep is not None:
                (keep / endpoint.replace("/", "__")).mkdir(parents=True, exist_ok=True)
                (keep / endpoint.replace("/", "__") / f"{photo['id']}.glb").write_bytes(body)
            checks = check_twin(path, photo, api_key=api_key)
    except Exception as exc:  # noqa: BLE001 - a render or judge failure is an error
        return {**out, "passed": False, "error": True, "code": type(exc).__name__}
    return judged(out, checks)


# --- a row ------------------------------------------------------------------------------------


def summarize(candidate: dict, twins: list[dict], price: dict | None, faces: int | None) -> dict:
    ok = [t for t in twins if not t["error"]]
    seconds = [t["seconds_to_glb"] for t in twins if "seconds_to_glb" in t]
    means = {name: round(statistics.fmean(t[name] for t in ok if t.get(name) is not None), 4) if any(t.get(name) is not None for t in ok) else None for name in CRITERIA}
    return {
        "model": candidate["name"],
        "endpoint": candidate["endpoint"],
        "score": round(statistics.fmean(t["points"] for t in ok), 4) if ok else 0.0,
        "pass_rate": round(sum(t["passed"] for t in ok) / len(ok), 4) if ok else 0.0,
        "twins": len(twins),
        "passed": sum(t["passed"] for t in ok),
        "errors": len(twins) - len(ok),
        "excluded": len(twins) - len(ok) > MAX_ERRORS,
        "criteria": means,
        "refusals": sorted({t["code"] for t in ok if not t.get("delivered", True) or not t.get("glb", True)}),
        "seconds_to_glb_p50": round(statistics.median(seconds), 1) if seconds else None,
        "faces": faces,
        "list_price": price,
        "scored_at": _now(),
        "twin_results": [{k: t.get(k) for k in ("photo_id", "passed", "error", "code", "delivered", "glb", *CRITERIA, "points")} for t in twins],
    }


def billing(fal_key: str, started: str, twins: list[dict]) -> dict:
    """Where to read this row's price: what fal billed ``key_id`` on the endpoint between
    ``started_at`` and ``finished_at``, over ``twins`` delivered GLBs. The board's key runs
    nothing else, so the bill is these twins alone (a reader with a usage key reads it)."""
    finished = (datetime.now(UTC) + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"key_id": fal_key.split(":", 1)[0], "started_at": started, "finished_at": finished, "twins": sum(1 for t in twins if t.get("delivered"))}


def upload_items(fal_key: str) -> dict[str, str]:
    return {p["id"]: clip.upload(fal_key, (HERE / p["file"]).read_bytes(), p["content_type"], Path(p["file"]).name) for p in items()["photos"]}


def score_model(candidate: dict, urls: dict, *, fal_key: str, api_key: str, concurrency: int, keep: Path | None) -> dict:
    props = model_inputs(candidate["endpoint"])
    started = _now()
    with concurrent.futures.ThreadPoolExecutor(max(1, concurrency)) as pool:
        twins = list(pool.map(lambda photo: score_twin(candidate["endpoint"], props, photo, urls, fal_key=fal_key, api_key=api_key, keep=keep), items()["photos"]))
    row = summarize(candidate, twins, clip.list_price(fal_key, candidate["endpoint"]), polycount(props)[2])
    return {**row, "billing": billing(fal_key, started, twins)}


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def empty_results() -> dict:
    spec = items()
    return {
        "object": "evalrank_mesh_generation_board",
        "schema_version": "1",
        "harness_version": HARNESS_VERSION,
        "metric": "mesh_score",
        "metric_direction": "higher",
        "prompt_sha256": PROMPT_SHA256,
        "item_set_sha256": item_set_sha256(spec),
        "faces": FACES,
        "views": len(VIEWS),
        "judges": list(JUDGES),
        "judge_effort": JUDGE_EFFORT,
        "datasets": [{
            "dataset_id": "evalrank-mesh-generation",
            "url": "boards/mesh-generation/items.json",
            "sha256": hashlib.sha256(ITEMS.read_bytes()).hexdigest(),
            "license": spec["license"],
            "attribution": spec["attribution"],
            "items": len(spec["photos"]),
        }],
        "updated_at": None,
        "models": [],
    }


IDENTITY = ("prompt_sha256", "item_set_sha256", "harness_version", "judges", "judge_effort", "faces", "views")


def load_results(path: Path) -> dict:
    fresh = empty_results()
    if not path.exists():
        return fresh
    current = json.loads(path.read_text(encoding="utf-8"))
    return current if all(current.get(key) == fresh[key] for key in IDENTITY) else fresh


def passers(results: dict, found: list[dict]) -> list[dict]:
    """Rows a pick could come from, best score first (undiscovered rows drop out)."""
    live = {c["endpoint"] for c in found}
    rows = [r for r in results["models"] if not r["excluded"] and r["pass_rate"] >= PASS_BAR and r["endpoint"] in live]
    return sorted(rows, key=lambda r: (-r["score"], r["endpoint"]))


def pick(results: dict, found: list[dict], wanted: set[str], *, rescore: bool) -> list[dict]:
    """Candidates to score: unscored ones, plus excluded ones under ``MAX_ATTEMPTS``."""
    todo = [c for c in found if (c["endpoint"] in wanted if wanted else True)]
    if rescore or wanted:
        return todo
    rows = {row["endpoint"]: row for row in results["models"]}
    return [
        c for c in todo
        if c["endpoint"] not in rows or (rows[c["endpoint"]]["excluded"] and rows[c["endpoint"]].get("attempts", 1) < MAX_ATTEMPTS)
    ]


def due_for_price(results: dict, found: list[dict], key_id: str, *, now: datetime) -> list[dict]:
    """Passers, best first, whose price is missing, from another key, or over ``REPRICE_DAYS`` old."""
    def stale(row: dict) -> bool:
        bill = row.get("billing")
        if not bill or bill["key_id"] != key_id:
            return True
        age = now - datetime.strptime(bill["finished_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        return age > timedelta(days=REPRICE_DAYS)
    return [row for row in passers(results, found) if stale(row)]


def reprice_row(row: dict, urls: dict, *, fal_key: str) -> dict:
    """One twin (the first photo) on the board key: a fresh ``billing`` window."""
    photo = items()["photos"][0]
    started = _now()
    result = clip.fal_run(fal_key, row["endpoint"], mesh_inputs(model_inputs(row["endpoint"]), urls[photo["id"]]), timeout=TWIN_TIMEOUT_SECONDS)
    if not is_glb(clip._retry(lambda: clip._fetch(glb_url(result)))):
        raise RuntimeError("not a GLB")
    return {**row, "billing": billing(fal_key, started, [{"delivered": True}])}


def attempts(results: dict, row: dict) -> int:
    prior = next((r for r in results["models"] if r["endpoint"] == row["endpoint"]), None)
    return prior.get("attempts", 1) + 1 if prior and prior["excluded"] else 1


def _save(results: dict, path: Path) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def calibrate(glbs: Path, *, api_key: str) -> list[dict]:
    """Judge GLBs already made (``<endpoint with __>/<photo id>.glb``): one row per endpoint.

    The owner's own scores for the same GLBs set how far the panel is trusted (a reader
    compares the rows' order with theirs); nothing is generated, so only judging is paid.
    """
    photos = {p["id"]: p for p in items()["photos"]}
    rows = []
    for folder in sorted(p for p in glbs.iterdir() if p.is_dir()):
        def _one(photo_id: str, folder: Path = folder) -> dict:
            out = {"photo_id": photo_id, "delivered": True, "glb": True}
            path = folder / f"{photo_id}.glb"
            if not path.exists() or not is_glb(path.read_bytes()):
                return {**out, "glb": False, "points": 0.0, "passed": False, "code": "not_a_glb", "error": False}
            try:
                return judged(out, check_twin(path, photos[photo_id], api_key=api_key))
            except Exception as exc:  # noqa: BLE001
                return {**out, "passed": False, "error": True, "code": type(exc).__name__}
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            twins = list(pool.map(_one, photos))
        endpoint = folder.name.replace("__", "/")
        rows.append(summarize({"endpoint": endpoint, "name": endpoint}, twins, None, None))
    return rows


def _verify_items() -> str | None:
    for photo in items()["photos"]:
        if hashlib.sha256((HERE / photo["file"]).read_bytes()).hexdigest() != photo["sha256"]:
            return photo["file"]
    return None


def main(argv: list[str] | None = None) -> int:  # noqa: C901, PLR0911, PLR0915 - one CLI
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--results", type=Path, required=True)
    run.add_argument("--models", default="", help="comma-separated fal endpoints; default: every unscored candidate")
    run.add_argument("--rescore", action="store_true")
    run.add_argument("--max-models", type=int, default=0, help="score at most this many models (the weekly cost cap)")
    run.add_argument("--keep-board", action="store_true", help="refuse instead of starting a new board when the prompt, items or panel changed")
    run.add_argument("--keep-glbs", type=Path, default=None, help="save every GLB here (for calibration)")
    run.add_argument("--concurrency", type=int, default=5, help="twins in flight per model")
    run.add_argument("--workers", type=int, default=2, help="models scored in parallel")
    cal = sub.add_parser("calibrate")
    cal.add_argument("--glbs", type=Path, required=True)
    sub.add_parser("candidates")
    rep = sub.add_parser("reprice", help="re-measure passers' prices with one twin each")
    rep.add_argument("--results", type=Path, required=True)
    rep.add_argument("--max-models", type=int, default=1, help="0 = every passer that is due")
    args = parser.parse_args(argv)

    if args.command == "candidates":
        for row in candidates():
            print(f"{row['endpoint']}\t{row['name']}")
        return 0
    if (bad := _verify_items()) is not None:
        print(f"error: {bad} does not match its pinned sha256", file=sys.stderr)
        return 2
    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    if args.command == "calibrate":
        if not api_key:
            print("error: OPENROUTER_API_KEY must be set", file=sys.stderr)
            return 2
        print(json.dumps(calibrate(args.glbs, api_key=api_key), indent=2))
        return 0
    fal_key = os.environ.get("FAL_API_KEY", "")
    if not fal_key or not api_key:
        print("error: FAL_API_KEY and OPENROUTER_API_KEY must both be set", file=sys.stderr)
        return 2

    results = load_results(args.results)
    found = candidates()
    if args.command == "reprice":
        due = due_for_price(results, found, fal_key.split(":", 1)[0], now=datetime.now(UTC))
        due = due[: args.max_models] if args.max_models else due
        if not due:
            print("no prices due", file=sys.stderr)
            return 0
        urls = upload_items(fal_key)
        for row in due:
            try:
                results = clip.merge(results, [reprice_row(row, urls, fal_key=fal_key)])
            except Exception as exc:  # noqa: BLE001 - one model's failure never stops the run
                print(f"{row['endpoint']}: reprice failed ({type(exc).__name__}: {exc})", file=sys.stderr)
                continue
            _save(results, args.results)
            print(f"{row['endpoint']}: repriced", file=sys.stderr)
        return 0
    if args.keep_board and args.results.exists() and not results["models"] and json.loads(args.results.read_text(encoding="utf-8"))["models"]:
        print("error: the board's prompt, items, renderer or panel changed; rescoring every model is a manual run", file=sys.stderr)
        return 3
    todo = pick(results, found, {name for name in args.models.split(",") if name}, rescore=args.rescore)
    todo = todo[: args.max_models] if args.max_models else todo
    if not todo:
        print("no candidates to score", file=sys.stderr)
        return 0
    if args.keep_glbs is not None:
        args.keep_glbs.mkdir(parents=True, exist_ok=True)
    urls = upload_items(fal_key)
    lock = threading.Lock()

    def _one(candidate: dict) -> None:
        nonlocal results
        try:
            row = score_model(candidate, urls, fal_key=fal_key, api_key=api_key, concurrency=args.concurrency, keep=args.keep_glbs)
        except Exception as exc:  # noqa: BLE001 - one model's failure never stops the run
            print(f"{candidate['endpoint']}: failed ({type(exc).__name__}: {exc}); not recorded", file=sys.stderr)
            return
        with lock:
            row["attempts"] = attempts(results, row)
            results = clip.merge(results, [row])
            _save(results, args.results)
            print(
                f"{row['endpoint']}: score={row['score']} pass_rate={row['pass_rate']} errors={row['errors']}"
                f" criteria={row['criteria']} refusals={row['refusals']}",
                file=sys.stderr,
            )

    with concurrent.futures.ThreadPoolExecutor(max(1, args.workers)) as workers:
        list(workers.map(_one, todo))
    print(f"{len(results['models'])} models on the board", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

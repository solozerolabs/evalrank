#!/usr/bin/env python3
"""EvalRank sound-generation board: a text prompt becomes a short sound effect.

Every candidate fal endpoint makes 40 sounds from EvalRank's own prompts (``items.json``: UI,
transitions, impacts, foley and 5-10 s ambience, 8 of each, every one with a target length), sent
exactly as a product sends them (``sound_inputs``: the prompt, the target length the schema
allows, one sample, the safety checker on, a lossless format when offered).

A clip PASSES only when every check passes:

* delivered: fal returned an audio file (a refusal fails the clip);
* audible: decoded, not silent (RMS at least ``MIN_RMS_DB`` and peak at least ``MIN_PEAK_DB``)
  and not clipped (under ``MAX_CLIPPED`` of samples at full scale);
* length: the audible span (leading and trailing silence under ``TRIM_DB`` trimmed, as a mixer
  trims it) fits the target: a one-shot (target up to ``ONE_SHOT_S``) at most 25% (or
  ``ONE_SHOT_SLACK_S``) longer, a shorter span being a crisp take of the same cue; a longer
  sound within 25% either way;
* match: at least 2 of the 3-vendor audio panel (``JUDGES``) pick the clip's own description out
  of 4 (it and 3 prompts from other categories, in a hash-fixed order) or "none of these",
  hearing the trimmed clip loudness-normalised (so no judge rewards a loud take) and never told
  the target length. A forced choice, not "does it match?": on the pilot the panel answered yes
  to 6 of 7 mismatched yes/no pairs, echoing the description it was given;
* quality: Audiobox Aesthetics production quality (PQ) at or above ``PQ_BAR``, for clips at least
  ``PQ_MIN_SECONDS`` audible (PQ scores 10 s windows, so a click's PQ is noise; it is published,
  not gated).

The board metric is the pass rate over the 40 prompts: a unit interval, higher is better. A
clip that could not be judged (a transport failure, fewer than two verdicts) is an error, not a
fail; a row with more than ``MAX_ERRORS`` errors is published ``excluded``, never ranked.

Every run also asks the panel about ``DECOYS`` delivered clips with their own description left
out of the options, and about one white-noise clip. A panel that picks a description for more
than ``MAX_DECOY_YES`` of them is matching words, not sounds: the run refuses to write the board.

Candidates are discovered every run with no hand list: every active fal text-to-audio endpoint
with a commercial license whose schema takes a text prompt and a length from at most 1 s to at
least 10 s, and that is not a music, song or speech model.

Usage (stdlib + ffmpeg; Audiobox needs ``pip install audiobox_aesthetics``; needs FAL_API_KEY
and OPENROUTER_API_KEY)::

    python3 harness.py run --results results.json --budget-usd 4.5
    python3 harness.py run --results results.json --models elevenlabs/sound-effects/v3
    python3 harness.py candidates
"""

from __future__ import annotations

import argparse
import array
import base64
import concurrent.futures
import hashlib
import importlib.util
import json
import math
import os
import re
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
# ponytail: the fal queue, upload and OpenRouter plumbing are the stylised-clip board's, loaded by
# path; its harness version is part of this board's identity.
_SPEC = importlib.util.spec_from_file_location("_stylised_clip_harness", HERE.parent / "stylised-clip" / "harness.py")
clip = importlib.util.module_from_spec(_SPEC)
sys.modules.setdefault("_stylised_clip_harness", clip)
_SPEC.loader.exec_module(clip)
Refused = clip.Refused

HARNESS_VERSION = f"1+clip{clip.HARNESS_VERSION}"
ITEMS = HERE / "items.json"
CATEGORY = "text-to-audio"
#: Chosen by measurement (README "Panel"): on the pilot's 40 clips plus white noise, each picks the
#: clip's description out of 4 and says "none" when it is left out. The first-planned panel
#: (gemini-3.8-flash, gpt-audio-mini, qwen) said "none" to 10 of 41 clear decoys; this one, 36.
JUDGES = ("qwen/qwen3.8-omni-flash", "google/gemini-4-carbon", "xiaomi/mimo-v2.6-pro")
_CHOICE = re.compile(r'"choice"\s*:\s*"([A-E])"')
MIN_JUDGES = 2
MAX_ERRORS = 2
MAX_ATTEMPTS = 3
PASS_BAR = 0.8  # 32 of 40: the pass rate a product picking one fallback generator requires
REPRICE_DAYS = 28
SOUND_TIMEOUT_SECONDS = 300
LENGTH_TOLERANCE = 0.25
ONE_SHOT_S = 1.5
TRIM_DB = -50
MIN_RMS_DB = -60.0
MIN_PEAK_DB = -50.0
MAX_CLIPPED = 0.001
JUDGE_RATE = 16_000
JUDGE_LUFS = -23
PQ_BAR = 4.5  # Audiobox PQ ~1-10: below every good pilot take (lowest 4.7: an airy sweep); catches broken audio
DECOYS = 16
MAX_DECOY_YES = 0.3  # a working panel measured 0.12 (41 decoys), the first-planned one 0.76
UNKNOWN_CLIP_USD = 0.05  # a run's budget estimate for an endpoint fal lists no price for
JUDGE_CLIP_USD = 0.002
TEXT_KEYS = ("prompt", "text")
LENGTH_KEYS = ("duration_seconds", "duration", "seconds_total")
FORMATS = (("output_format", ("wav", "pcm_44100", "flac")), ("audio_format", ("wav", "flac")), ("upload_audio_format", ("wav",)))
OUTPUTS = ("audio_file", "audio", "audios")
NOT_SFX = re.compile(r"music|song|tts|speech|dialogue|podcast|lyria|instrumental|soundtrack|voice|lora")
#: Stable Audio Open's community licence caps a user's revenue at $1M, whatever fal labels it.
NEVER = frozenset({"fal-ai/stable-audio"})
ONE_SHOT_SLACK_S = 0.25
PQ_MIN_SECONDS = 1.0  # shorter clips get a noisy PQ (it scores 10 s windows): not gated
CHECKS = ("delivered", "audible", "length", "match", "quality")

LETTERS = ("A", "B", "C", "D")
NONE = "E"
JUDGE_PROMPT = (
    "You are checking a sound effect a generator made. Listen to the audio and write in `heard`"
    " what you actually hear, in a few words. Then choose which description below it was made"
    " from: the one whose sound is clearly there and is the main thing heard. If none clearly"
    " matches (a different sound, mostly music or speech, noise, or too garbled to tell), choose"
    " E. Ignore loudness and length.\n"
    "{options}\n"
    "E. none of these\n"
    'Reply with only this JSON object: {{"heard": "<what you hear>", "choice": "<A, B, C, D or E>"}}'
)
PROMPT_SHA256 = hashlib.sha256(
    json.dumps([JUDGE_PROMPT, LENGTH_TOLERANCE, ONE_SHOT_S, ONE_SHOT_SLACK_S, PQ_MIN_SECONDS, TRIM_DB, MIN_RMS_DB, MIN_PEAK_DB, MAX_CLIPPED, JUDGE_RATE, JUDGE_LUFS, PQ_BAR]).encode()
).hexdigest()


def items() -> dict:
    return json.loads(ITEMS.read_text(encoding="utf-8"))


def item_set_sha256(spec: dict) -> str:
    return hashlib.sha256(json.dumps([(p["id"], p["category"], p["seconds"], p["prompt"]) for p in spec["prompts"]]).encode()).hexdigest()


# --- candidates (a product's pool rule) -------------------------------------------------------


def model_inputs(endpoint: str) -> dict:
    # The mesh board's request_props: the *Input with a prompt, refs resolved one level.
    url = f"{clip.FAL_OPENAPI}?endpoint_id={urllib.parse.quote(endpoint, safe='/')}"
    return _request_props(json.loads(clip._retry(lambda: clip._fetch(url))))


def _request_props(doc: dict) -> dict:
    schemas = doc.get("components", {}).get("schemas", {})
    inputs = [v.get("properties", {}) for k, v in schemas.items() if k.endswith("Input")]
    props = next((p for p in inputs if any(k in p for k in TEXT_KEYS)), inputs[0] if inputs else {})

    def _one(prop: object) -> object:
        if not isinstance(prop, dict):
            return prop
        ref = prop.get("$ref") or next((p["$ref"] for p in prop.get("allOf", []) if isinstance(p, dict) and "$ref" in p), None)
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            return {**schemas.get(ref.rsplit("/", 1)[1], {}), **{k: v for k, v in prop.items() if k not in {"$ref", "allOf"}}}
        return prop

    return {name: _one(prop) for name, prop in props.items()}


def _number(prop: dict) -> dict:
    """The numeric branch of a property (read through an ``anyOf`` with null)."""
    for branch in (prop, *prop.get("anyOf", [])):
        if isinstance(branch, dict) and branch.get("type") in {"number", "integer"}:
            return branch
    return prop


def length_input(props: dict) -> tuple[str, float, float, bool]:
    """``(input, minimum, maximum, integer)`` of the schema's length input."""
    key = next((k for k in LENGTH_KEYS if k in props), None)
    if key is None:
        raise Refused("no_length_input")
    branch = _number(props[key])
    return key, float(branch.get("minimum") or 0), float(branch.get("maximum") or 600), branch.get("type") == "integer"


def asked_seconds(props: dict, seconds: float) -> float | int:
    """The target length the schema allows: clamped into its range, rounded UP when it takes
    whole seconds (a mixer trims a longer take; a shorter one cannot be grown)."""
    _key, low, high, integer = length_input(props)
    value = min(max(seconds, low), high)
    return math.ceil(value) if integer else round(value, 2)


def sound_inputs(props: dict, prompt: str, seconds: float) -> dict:
    """The request a product sends this endpoint for one sound."""
    text = next((k for k in TEXT_KEYS if k in props), None)
    if text is None:
        raise Refused("no_text_input")
    key = length_input(props)[0]
    out: dict = {text: prompt, key: asked_seconds(props, seconds)}
    if "enable_safety_checker" in props:
        out["enable_safety_checker"] = True
    if "num_samples" in props:
        out["num_samples"] = 1
    if "loop" in props:
        out["loop"] = False
    for name, wanted in FORMATS:
        offered = (props.get(name) or {}).get("enum") or []
        if fmt := next((f for f in wanted if f in offered), None):
            out[name] = fmt
    return out


def in_pool(entry: dict, props: dict) -> bool:
    """Commercial, not a music, song or speech model, a text prompt in, and a length input that
    reaches down to a 1 s cue and up to a 10 s ambience."""
    if entry.get("license") != "commercial" or NOT_SFX.search(entry["endpoint"]) or entry["endpoint"] in NEVER:
        return False
    try:
        sound_inputs(props, "probe", 1)
        _key, low, high, _integer = length_input(props)
    except Refused:
        return False
    return low <= 1 and high >= 10  # noqa: PLR2004


def fal_endpoints() -> list[dict]:
    """Every active fal text-to-audio endpoint with its license (fal pages at 100)."""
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


def _props_or_none(endpoint: str) -> dict | None:
    try:
        return model_inputs(endpoint)
    except (urllib.error.HTTPError, OSError, json.JSONDecodeError):
        return None


def candidates() -> list[dict]:
    endpoints = fal_endpoints()
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        props = list(pool.map(lambda row: _props_or_none(row["endpoint"]), endpoints))
    return sorted(
        ({"endpoint": row["endpoint"], "name": row["name"]} for row, p in zip(endpoints, props, strict=True) if p is not None and in_pool(row, p)),
        key=lambda row: row["endpoint"],
    )


# --- one sound --------------------------------------------------------------------------------


def audio_url(result: dict) -> str:
    """The first audio file in fal's result, whichever field the endpoint names it."""
    for field in OUTPUTS:
        value = result.get(field)
        value = value[0] if isinstance(value, list) and value else value
        if isinstance(value, dict) and isinstance(value.get("url"), str):
            return value["url"]
    raise Refused("no_audio")


def decode(path: Path, *, rate: int = 48_000) -> array.array:
    """Mono signed 16-bit samples at ``rate``."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
        check=True, capture_output=True, timeout=120,
    ).stdout
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) - len(raw) % 2])
    return samples


def _db(value: float) -> float:
    return 20 * math.log10(value) if value > 0 else -math.inf


def measure(samples: array.array, *, rate: int = 48_000) -> dict:
    """Stage A: level, clipping, and the audible span a mixer keeps."""
    n = len(samples)
    if n == 0:
        return {"seconds": 0.0, "audible_seconds": 0.0, "lead_seconds": 0.0, "rms_db": -math.inf, "peak_db": -math.inf, "clipped": 0.0}
    full = 32767
    peak = max(abs(s) for s in samples) / full
    rms = math.sqrt(sum(s * s for s in samples) / n) / full
    floor = full * 10 ** (TRIM_DB / 20)
    loud = [i for i in range(0, n, rate // 100) if max(abs(s) for s in samples[i : i + rate // 100]) >= floor]
    start, end = (loud[0], min(n, loud[-1] + rate // 100)) if loud else (0, 0)
    return {
        "seconds": round(n / rate, 3),
        "audible_seconds": round((end - start) / rate, 3),
        "lead_seconds": round(start / rate, 3),
        "rms_db": round(_db(rms), 1),
        "peak_db": round(_db(peak), 1),
        "clipped": round(sum(1 for s in samples if abs(s) >= full - 32) / n, 5),
    }


def audible(m: dict) -> bool:
    return m["rms_db"] >= MIN_RMS_DB and m["peak_db"] >= MIN_PEAK_DB and m["clipped"] <= MAX_CLIPPED


def length_ok(m: dict, target: float) -> bool:
    span = m["audible_seconds"]
    if span <= 0:
        return False
    if target <= ONE_SHOT_S:
        return span <= max(target * (1 + LENGTH_TOLERANCE), target + ONE_SHOT_SLACK_S)
    return abs(span - target) <= target * LENGTH_TOLERANCE


def judge_wav(path: Path, m: dict) -> bytes:
    """The clip a judge hears: the audible span, loudness-normalised, 16 kHz mono wav."""
    start, span = m["lead_seconds"], max(m["audible_seconds"], 0.1)
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(span), "-i", str(path),
         "-af", f"loudnorm=I={JUDGE_LUFS}:TP=-2", "-ac", "1", "-ar", str(JUDGE_RATE), "-f", "wav", "-"],
        check=True, capture_output=True, timeout=120,
    ).stdout


def _rank(*parts: str) -> str:
    return hashlib.sha256("/".join(parts).encode()).hexdigest()


def one_shot(item: dict) -> bool:
    return item["seconds"] <= ONE_SHOT_S


def choices(item: dict, *, with_target: bool = True) -> tuple[list[str], int | None]:
    """The 4 descriptions a judge chooses among and the target's place (None when it is left
    out). With the target, the distractors are prompts from other categories (close calls
    included: the question is whether the judge can tell them apart). Without it (a decoy), they
    are of the other kind (sustained sounds for a one-shot, one-shots for a sustained sound), so
    "none of these" is the one right answer. Which prompts, and the order, are fixed by hashes:
    every judge and every run hears the same question."""
    if with_target:
        pool = [p for p in items()["prompts"] if p["category"] != item["category"]]
    else:
        pool = [p for p in items()["prompts"] if one_shot(p) != one_shot(item)]
    others = sorted(pool, key=lambda p: _rank(item["id"], p["id"]))
    picked = [item, *others[:3]] if with_target else others[:4]
    ordered = sorted(picked, key=lambda p: _rank("order", item["id"], p["id"]))
    return [p["prompt"] for p in ordered], (ordered.index(item) if with_target else None)


def judge(api_key: str, model: str, options: list[str], target: int | None, wav: bytes) -> bool | None:
    """Whether one judge picked the target out (or, with no target, picked none), or None when
    it could not answer."""
    listed = "\n".join(f"{letter}. {text}" for letter, text in zip(LETTERS, options, strict=True))
    # No response_format or reasoning: not every audio judge's provider takes them, and the
    # panel was calibrated on exactly this request (the prompt spells out the JSON).
    request = {
        "model": model,
        "max_tokens": 3000,
        "temperature": 0,
        "messages": [{"role": "user", "content": [
            {"type": "input_audio", "input_audio": {"data": base64.b64encode(wav).decode(), "format": "wav"}},
            {"type": "text", "text": JUDGE_PROMPT.format(options=listed)},
        ]}],
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        reply = json.loads(clip._retry(lambda: clip._fetch(f"{clip.OPENROUTER}/chat/completions", headers=headers, data=json.dumps(request).encode())))
        text = ((reply.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    except (urllib.error.HTTPError, OSError, json.JSONDecodeError, AttributeError, TypeError, ValueError):
        return None
    found = _CHOICE.search(text)
    if found is None:
        return None
    return found.group(1) == (NONE if target is None else LETTERS[target])


def panel(verdicts: list[bool | None]) -> bool | None:
    """At least 2 yes; None below ``MIN_JUDGES`` answers or when the answers cannot decide."""
    got = [v for v in verdicts if v is not None]
    if len(got) < MIN_JUDGES:
        return None
    yes = sum(got)
    if yes >= MIN_JUDGES:
        return True
    return False if len(got) - yes > len(JUDGES) - MIN_JUDGES else None


_PQ_LOCK = threading.Lock()
_PREDICTOR = None


def pq(path: Path) -> float:
    """Audiobox Aesthetics production quality of one file (the model loads once)."""
    global _PREDICTOR  # noqa: PLW0603 - one model per process
    with _PQ_LOCK:
        if _PREDICTOR is None:
            from audiobox_aesthetics.infer import initialize_predictor  # noqa: PLC0415 - optional, heavy

            _PREDICTOR = initialize_predictor()
        import torch  # noqa: PLC0415 - Audiobox's own dependency

        # A decoded tensor, not a path: torchaudio's file loader now needs torchcodec.
        wav = torch.tensor(decode(path, rate=JUDGE_RATE), dtype=torch.float32).unsqueeze(0) / 32768
        return float(_PREDICTOR.forward([{"path": wav, "sample_rate": JUDGE_RATE}])[0]["PQ"])


def check_sound(path: Path, item: dict, *, api_key: str) -> dict:
    """Stage A, the panel and PQ for one file on disk (the panel only hears audible clips)."""
    m = measure(decode(path))
    out = {**m, "audible": audible(m), "length": length_ok(m, item["seconds"])}
    if not out["audible"]:
        return {**out, "match": False, "quality": False, "verdicts": []}
    with tempfile.TemporaryDirectory() as tmp:
        heard = Path(tmp) / "heard.wav"
        heard.write_bytes(judge_wav(path, m))
        options, target = choices(item)
        verdicts = [judge(api_key, model, options, target, heard.read_bytes()) for model in JUDGES]
        score = pq(heard)
    gated = m["audible_seconds"] >= PQ_MIN_SECONDS
    return {**out, "match": panel(verdicts), "verdicts": verdicts, "pq": round(score, 3), "quality": score >= PQ_BAR or not gated}


def judged(out: dict, checks: dict) -> dict:
    if checks["match"] is None:
        return {**out, **checks, "passed": False, "error": True, "code": "panel_unanswered"}
    return {**out, **checks, "passed": all(checks[name] for name in CHECKS[1:]), "error": False}


def score_sound(endpoint: str, props: dict, item: dict, *, fal_key: str, api_key: str, keep: Path | None) -> dict:
    out = {"item_id": item["id"], "category": item["category"]}
    started = time.monotonic()
    try:
        result = clip.fal_run(fal_key, endpoint, sound_inputs(props, item["prompt"], item["seconds"]), timeout=SOUND_TIMEOUT_SECONDS)
        body = clip._retry(lambda: clip._fetch(audio_url(result)))
    except Refused as exc:
        return {**out, "delivered": False, "passed": False, "code": str(exc), "error": False}
    except Exception as exc:  # noqa: BLE001 - transport trouble is an error, retried next run
        return {**out, "passed": False, "error": True, "code": type(exc).__name__}
    out |= {"delivered": True, "seconds_to_audio": round(time.monotonic() - started, 1)}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sound"
            path.write_bytes(body)
            if keep is not None:
                (keep / endpoint.replace("/", "__")).mkdir(parents=True, exist_ok=True)
                (keep / endpoint.replace("/", "__") / item["id"]).write_bytes(body)
            checks = check_sound(path, item, api_key=api_key)
    except Exception as exc:  # noqa: BLE001 - a decode, judge or PQ failure is an error
        return {**out, "passed": False, "error": True, "code": type(exc).__name__}
    return judged(out, checks)


# --- a row ------------------------------------------------------------------------------------


def _p50(values: list[float]) -> float | None:
    return round(sorted(values)[len(values) // 2], 1) if values else None


def summarize(candidate: dict, sounds: list[dict], price: dict | None) -> dict:
    ok = [s for s in sounds if not s["error"]]
    by_category: dict[str, list[dict]] = {}
    for s in ok:
        by_category.setdefault(s["category"], []).append(s)
    return {
        "model": candidate["name"],
        "endpoint": candidate["endpoint"],
        "score": round(sum(s["passed"] for s in ok) / len(ok), 4) if ok else 0.0,
        "sounds": len(sounds),
        "passed": sum(s["passed"] for s in ok),
        "errors": len(sounds) - len(ok),
        "excluded": len(sounds) - len(ok) > MAX_ERRORS,
        "check_passes": {name: sum(bool(s.get(name)) for s in ok) for name in CHECKS},
        "categories": {name: round(sum(s["passed"] for s in rows) / len(rows), 4) for name, rows in sorted(by_category.items())},
        "refusals": sorted({s["code"] for s in ok if not s.get("delivered", True)}),
        "seconds_to_audio_p50": _p50([s["seconds_to_audio"] for s in sounds if "seconds_to_audio" in s]),
        "list_price": price,
        "scored_at": _now(),
        "sound_results": [
            {k: s.get(k) for k in ("item_id", "passed", "error", "code", *CHECKS, "audible_seconds", "pq", "verdicts")}
            for s in sounds
        ],
    }


def billing(fal_key: str, started: str, sounds: list[dict]) -> dict:
    """Where to read this row's price: what fal billed ``key_id`` on the endpoint between
    ``started_at`` and ``finished_at``, over ``sounds`` delivered files. The board's key runs
    nothing else, so the bill is these sounds alone (a reader with a usage key reads it)."""
    finished = (datetime.now(UTC) + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"key_id": fal_key.split(":", 1)[0], "started_at": started, "finished_at": finished, "sounds": sum(1 for s in sounds if s.get("delivered"))}


def score_model(candidate: dict, *, fal_key: str, api_key: str, concurrency: int, keep: Path | None) -> dict:
    props = model_inputs(candidate["endpoint"])
    started = _now()
    with concurrent.futures.ThreadPoolExecutor(max(1, concurrency)) as pool:
        sounds = list(pool.map(lambda item: score_sound(candidate["endpoint"], props, item, fal_key=fal_key, api_key=api_key, keep=keep), items()["prompts"]))
    return {**summarize(candidate, sounds, clip.list_price(fal_key, candidate["endpoint"])), "billing": billing(fal_key, started, sounds)}


def estimate_usd(price: dict | None) -> float:
    """One model's run on the board from fal's list price, judges included."""
    spec = items()["prompts"]
    seconds = sum(p["seconds"] for p in spec)
    unit = (price or {}).get("unit") or ""
    per = float((price or {}).get("unit_price") or 0)
    generate = {"seconds": per * seconds, "minutes": per * seconds / 60, "audios": per * len(spec)}.get(unit, UNKNOWN_CLIP_USD * len(spec))
    return round(generate + JUDGE_CLIP_USD * len(JUDGES) * len(spec), 4)


def within_budget(todo: list[dict], budget: float, price_of) -> tuple[list[dict], list[dict]]:
    """Cheapest first, the candidates whose estimates fit ``budget``; and the rest."""
    chosen, left, spent = [], [], 0.0
    for c in sorted(todo, key=lambda c: (estimate_usd(price_of(c["endpoint"])), c["endpoint"])):
        cost = estimate_usd(price_of(c["endpoint"]))
        if spent + cost <= budget:
            chosen.append(c)
            spent += cost
        else:
            left.append(c)
    return chosen, left


# --- the panel's own check --------------------------------------------------------------------


def decoy_pairs(rows: list[dict], keep: Path) -> list[tuple[Path, dict]]:
    """``DECOYS`` audible clips, spread over the board's prompts, each to be asked about without
    its own description among the options."""
    by_id = {p["id"]: p for p in items()["prompts"]}
    heard = [
        (keep / row["endpoint"].replace("/", "__") / s["item_id"], by_id[s["item_id"]])
        for row in rows for s in row["sound_results"] if s.get("audible")
    ]
    heard = [(path, item) for path, item in heard if path.exists()]
    step = max(1, len(heard) // DECOYS)
    return heard[::step][:DECOYS]


def noise(workdir: Path) -> Path:
    """Two seconds of white noise: no description fits it."""
    out = workdir / "noise.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=d=2:a=0.3", "-ar", "48000", str(out)], check=True)
    return out


def decoy_check(pairs: list[tuple[Path, dict]], *, api_key: str) -> dict:
    """How often the panel picked a description when the right one was not offered (white noise
    is one more decoy): a panel that picks anyway is matching words, not sounds."""
    yes = judged_n = 0
    per_judge = dict.fromkeys(JUDGES, 0)
    sustained = next(p for p in items()["prompts"] if not one_shot(p))  # noise is asked about one-shots
    pairs = [*pairs, (noise(Path(tempfile.mkdtemp(prefix="sound-noise-"))), sustained)]
    for path, item in pairs:
        wav = judge_wav(path, measure(decode(path)))
        options, _ = choices(item, with_target=False)
        verdicts = [judge(api_key, model, options, None, wav) for model in JUDGES]
        for model, verdict in zip(JUDGES, verdicts, strict=True):
            per_judge[model] += verdict is False
        if (agreed := panel(verdicts)) is not None:
            judged_n += 1
            yes += not agreed
    return {"pairs": len(pairs), "judged": judged_n, "false_yes": yes, "judge_false_yes": per_judge}


def rejudge(sounds: Path, *, api_key: str) -> list[dict]:
    """Judge sounds already made (``<endpoint with __>/<item id>``): one row per endpoint, no
    generation paid (a changed panel or bar is re-checked for the price of judging)."""
    spec = {p["id"]: p for p in items()["prompts"]}
    rows = []
    for folder in sorted(p for p in sounds.iterdir() if p.is_dir()):
        def _one(item: dict, folder: Path = folder) -> dict:
            out = {"item_id": item["id"], "category": item["category"], "delivered": (folder / item["id"]).exists()}
            if not out["delivered"]:
                return {**out, "passed": False, "code": "missing", "error": False}
            try:
                return judged(out, check_sound(folder / item["id"], item, api_key=api_key))
            except Exception as exc:  # noqa: BLE001
                return {**out, "passed": False, "error": True, "code": type(exc).__name__}
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            done = list(pool.map(_one, spec.values()))
        endpoint = folder.name.replace("__", "/")
        rows.append(summarize({"endpoint": endpoint, "name": endpoint}, done, None))
    return rows


# --- the results file -------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def empty_results() -> dict:
    spec = items()
    return {
        "object": "evalrank_sound_generation_board",
        "schema_version": "1",
        "harness_version": HARNESS_VERSION,
        "metric": "sound_pass_rate",
        "metric_direction": "higher",
        "prompt_sha256": PROMPT_SHA256,
        "item_set_sha256": item_set_sha256(spec),
        "length_tolerance": LENGTH_TOLERANCE,
        "pq_bar": PQ_BAR,
        "judges": list(JUDGES),
        "datasets": [{
            "dataset_id": "evalrank-sound-generation",
            "url": "boards/sound-generation/items.json",
            "sha256": hashlib.sha256(ITEMS.read_bytes()).hexdigest(),
            "license": spec["license"],
            "attribution": spec["attribution"],
            "items": len(spec["prompts"]),
        }],
        "decoys": {"pairs": 0, "judged": 0, "false_yes": 0, "judge_false_yes": dict.fromkeys(JUDGES, 0)},
        "updated_at": None,
        "models": [],
    }


IDENTITY = ("prompt_sha256", "item_set_sha256", "harness_version", "judges", "length_tolerance", "pq_bar")


def load_results(path: Path) -> dict:
    fresh = empty_results()
    if not path.exists():
        return fresh
    current = json.loads(path.read_text(encoding="utf-8"))
    return current if all(current.get(key) == fresh[key] for key in IDENTITY) else fresh


def pick(results: dict, found: list[dict], wanted: set[str], *, rescore: bool) -> list[dict]:
    """Candidates to score: unscored ones, plus excluded ones under ``MAX_ATTEMPTS``."""
    todo = [c for c in found if (c["endpoint"] in wanted if wanted else True)]
    if rescore or wanted:
        return todo
    rows = {row["endpoint"]: row for row in results["models"]}
    return [c for c in todo if c["endpoint"] not in rows or (rows[c["endpoint"]]["excluded"] and rows[c["endpoint"]].get("attempts", 1) < MAX_ATTEMPTS)]


def attempts(results: dict, row: dict) -> int:
    prior = next((r for r in results["models"] if r["endpoint"] == row["endpoint"]), None)
    return prior.get("attempts", 1) + 1 if prior and prior["excluded"] else 1


def _save(results: dict, path: Path) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:  # noqa: C901, PLR0911, PLR0915 - one CLI
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--results", type=Path, required=True)
    run.add_argument("--models", default="", help="comma-separated fal endpoints; default: every unscored candidate")
    run.add_argument("--rescore", action="store_true")
    run.add_argument("--budget-usd", type=float, default=5.0, help="score the cheapest candidates whose list-price estimates fit")
    run.add_argument("--keep-board", action="store_true", help="refuse instead of starting a new board when the prompt, items or panel changed")
    run.add_argument("--keep-sounds", type=Path, default=None, help="save every sound here")
    run.add_argument("--concurrency", type=int, default=8, help="sounds in flight per model")
    run.add_argument("--workers", type=int, default=3, help="models scored in parallel")
    sub.add_parser("candidates")
    rej = sub.add_parser("judge", help="re-judge kept sounds (judging cost only)")
    rej.add_argument("--sounds", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "candidates":
        for row in candidates():
            print(f"{row['endpoint']}\t{row['name']}")
        return 0
    fal_key, api_key = os.environ.get("FAL_API_KEY", ""), os.environ.get("OPENROUTER_API_KEY", "")
    if args.command == "judge":
        rows = rejudge(args.sounds, api_key=api_key)
        print(json.dumps({"models": rows, "decoys": decoy_check(decoy_pairs(rows, args.sounds), api_key=api_key)}, indent=2))
        return 0
    if not fal_key or not api_key:
        print("error: FAL_API_KEY and OPENROUTER_API_KEY must both be set", file=sys.stderr)
        return 2
    results = load_results(args.results)
    if args.keep_board and args.results.exists() and not results["models"] and json.loads(args.results.read_text(encoding="utf-8"))["models"]:
        print("error: the board's prompt, items or panel changed; rescoring every model is a manual run", file=sys.stderr)
        return 3
    todo = pick(results, candidates(), {name for name in args.models.split(",") if name}, rescore=args.rescore)
    prices = {c["endpoint"]: clip.list_price(fal_key, c["endpoint"]) for c in todo}
    todo, left = within_budget(todo, args.budget_usd, prices.get)
    for c in left:
        print(f"{c['endpoint']}: over this run's budget (~${estimate_usd(prices[c['endpoint']])}); left for a later run", file=sys.stderr)
    if not todo:
        print("no candidates to score", file=sys.stderr)
        return 0
    keep = args.keep_sounds or Path(tempfile.mkdtemp(prefix="sound-board-"))
    keep.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    lock = threading.Lock()

    def _one(candidate: dict) -> None:
        try:
            row = score_model(candidate, fal_key=fal_key, api_key=api_key, concurrency=args.concurrency, keep=keep)
        except Exception as exc:  # noqa: BLE001 - one model's failure never stops the run
            print(f"{candidate['endpoint']}: failed ({type(exc).__name__}: {exc}); not recorded", file=sys.stderr)
            return
        with lock:
            rows.append(row)
        print(f"{row['endpoint']}: score={row['score']} errors={row['errors']} checks={row['check_passes']} categories={row['categories']}", file=sys.stderr)

    with concurrent.futures.ThreadPoolExecutor(max(1, args.workers)) as workers:
        list(workers.map(_one, todo))
    decoys = decoy_check(decoy_pairs(sorted(rows, key=lambda r: r["endpoint"]), keep), api_key=api_key)
    print(f"decoys: {decoys}", file=sys.stderr)
    if decoys["judged"] and decoys["false_yes"] > MAX_DECOY_YES * decoys["judged"]:
        print("error: the panel said yes to too many mismatched prompts; the board is not written", file=sys.stderr)
        return 4
    for row in rows:
        row["attempts"] = attempts(results, row)
    results = clip.merge(results, rows)
    results["decoys"] = decoys
    _save(results, args.results)
    print(f"{len(results['models'])} models on the board", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

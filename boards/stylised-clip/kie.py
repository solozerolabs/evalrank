"""Kie (api.kie.ai) as a second host for the stylised-clip board.

A model Kie also serves is boarded on Kie only when Kie's public list price for the clip the
board sends is below that model's fal list price per clip (an offer is measured only where it could lead): a dearer
offer could never lead, so its clips would be wasted spend. The Kie row is its own row: same
``model`` as the fal row, ``host: "kie"``, Kie's model id as ``endpoint``.

* Input schema: the OpenAPI 3.0.1 block on the model's docs page (indexed by ``llms.txt``),
  read with a small YAML-subset reader (stdlib only, like every board).
* Shaping: the fal rules (``harness.shape``) with Kie's key names (``first_frame_url``,
  ``image_urls``, ``sound``), plus each required input the schema gives a default.
* Run: ``POST /api/v1/jobs/createTask {model, input}``, then ``GET /api/v1/jobs/recordInfo``.
  Kie answers HTTP 200 with an error ``code`` in the body, so every body's ``code`` is checked.
* Bill: ``recordInfo.creditsConsumed`` x $0.005, the task's own charge.

Loaded by ``harness.py`` (``_load_kie``), which binds ``clip`` to its own namespace.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse

KIE_JOBS = "https://api.kie.ai/api/v1/jobs"
KIE_PRICES = "https://api.kie.ai/client/v1/model-pricing/page"
KIE_DOCS_INDEX = "https://docs.kie.ai/llms.txt"
USD_PER_CREDIT = 0.005
PRICE_PAGE_SIZE = 100  # Kie refuses larger pages
IMAGE_KEYS = ("image_url", "start_image_url", "first_frame_url", "image_urls", "input_urls")
#: createTask codes that mean Kie did NOT accept the task (rate limit, maintenance). A 500 or a
#: network error may hide an accepted, billed task, so create is never resubmitted on those.
CREATE_BUSY = {429, 455}
POLL_BUSY = {429, 455, 500}  # a recordInfo read only: reading again never starts a task
SUBMIT_WAITS_S = (2, 4, 8, 15, 30)
REFUSAL_WORDS = ("sensitive", "policy", "moderation", "nsfw", "prohibited", "violat", "inappropriate")


class _Bound:
    """The harness's live namespace: a test patching ``harness.X`` is seen here too."""

    def __init__(self, namespace: dict) -> None:
        self.__dict__["_ns"] = namespace

    def __getattr__(self, name: str):
        return self.__dict__["_ns"][name]


clip = None  # set by ``bind``


def bind(namespace: dict) -> None:
    global clip  # noqa: PLW0603 - one harness per process binds its plumbing
    clip = _Bound(namespace)


# --- a YAML subset (the docs' OpenAPI blocks) -------------------------------------------------

_KEY = re.compile(r"""^(?:'([^']*)'|"([^"]*)"|([^\s'"#:][^:]*?)):(?:\s+(.*))?$""")
_BLOCK_SCALAR = {"|", "|-", "|+", ">", ">-", ">+"}


def _scalar(text: str) -> object:
    t = text.strip()
    if t in {"", "~", "null"}:
        return None
    if t in {"true", "false"}:
        return t == "true"
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
        return t[1:-1]
    if t.startswith("[") and t.endswith("]"):
        return [_scalar(x) for x in t[1:-1].split(",") if x.strip()]
    for kind in (int, float):
        try:
            return kind(t)
        except ValueError:
            pass
    return t


def _is_item(line: str) -> bool:
    return line == "-" or line.startswith("- ")


def _skip_deeper(lines: list, i: int, indent: int) -> int:
    while i < len(lines) and lines[i][0] > indent:
        i += 1
    return i


def _block(lines: list, i: int, indent: int) -> tuple[object, int]:
    return _sequence(lines, i, indent) if _is_item(lines[i][1]) else _mapping(lines, i, indent)


def _sequence(lines: list, i: int, indent: int) -> tuple[list, int]:
    out: list = []
    while i < len(lines) and lines[i][0] == indent and _is_item(lines[i][1]):
        item = lines[i][1][1:].strip()
        if not item:
            if i + 1 < len(lines) and lines[i + 1][0] > indent:
                value, i = _block(lines, i + 1, lines[i + 1][0])
            else:
                value, i = None, i + 1
        elif _KEY.match(item):
            # "- key: value" opens a mapping whose keys sit two columns in
            lines = [*lines[:i], (indent + 2, item), *lines[i + 1:]]
            value, i = _mapping(lines, i, indent + 2)
        else:
            value, i = _scalar(item), _skip_deeper(lines, i + 1, indent)
        out.append(value)
    return out, i


def _mapping(lines: list, i: int, indent: int) -> tuple[dict, int]:
    out: dict = {}
    while i < len(lines) and lines[i][0] >= indent:
        if lines[i][0] > indent or _is_item(lines[i][1]):
            i += 1  # stray deeper line: never loop on it
            continue
        match = _KEY.match(lines[i][1])
        if not match:
            i += 1
            continue
        key = next(g for g in match.groups()[:3] if g is not None)
        rest = (match.group(4) or "").strip()
        i += 1
        if rest in _BLOCK_SCALAR:
            end = _skip_deeper(lines, i, indent)
            value: object = " ".join(text for _, text in lines[i:end])
            i = end
        elif rest == "" and i < len(lines) and lines[i][0] > indent:
            value, i = _block(lines, i, lines[i][0])
        elif rest == "" and i < len(lines) and lines[i][0] == indent and _is_item(lines[i][1]):
            value, i = _sequence(lines, i, indent)
        else:
            value = _scalar(rest) if rest else None
            i = _skip_deeper(lines, i, indent)  # a plain scalar's continuation lines
        out[key] = value
    return out, i


def parse_yaml(text: str) -> object:
    lines = [(len(raw) - len(raw.lstrip(" ")), raw.strip()) for raw in text.splitlines()]
    lines = [(n, t) for n, t in lines if t and not t.startswith("#")]
    return _block(lines, 0, lines[0][0])[0] if lines else None


def openapi_schema(page: str) -> tuple[list[str], dict] | None:
    """``(model ids, {"properties", "required"})`` of a docs page's createTask ``input``."""
    for block in re.findall(r"```ya?ml\n(.*?)\n```", page, flags=re.DOTALL):
        doc = parse_yaml(block)
        paths = doc.get("paths") if isinstance(doc, dict) else None
        for path, ops in (paths or {}).items():
            if not str(path).endswith("/jobs/createTask") or not isinstance(ops, dict):
                continue
            try:
                body = ops["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]
                models, inp = body["model"].get("enum") or [body["model"].get("default")], body["input"]
            except (KeyError, TypeError, AttributeError):
                continue
            if isinstance(inp, dict) and isinstance(inp.get("properties"), dict):
                props = {name: _with_prose_bounds(prop) for name, prop in inp["properties"].items()}
                return [m for m in models if m], {"properties": props, "required": list(inp.get("required") or [])}
    return None


_PROSE_BOUND = re.compile(r"\b(Minimum|Maximum):\s*(-?\d+(?:\.\d+)?)")


def _with_prose_bounds(prop: object) -> object:
    """Kie states some limits only in prose ("(Minimum: 6, Maximum: 30, Step: 1)"); lift them
    into ``minimum``/``maximum`` so the shaping rule sees them. Stated keys win."""
    if not isinstance(prop, dict):
        return prop
    found = {k.lower(): float(v) for k, v in _PROSE_BOUND.findall(str(prop.get("description") or ""))}
    return {**prop, **{k: int(v) if v.is_integer() else v for k, v in found.items() if k not in prop}}


# --- discovery --------------------------------------------------------------------------------

_SCHEMAS: dict[str, dict | None] = {}
_PAGES: dict[str, str] = {}


def _get(url: str) -> str:
    return clip._retry(lambda: clip._fetch(url)).decode("utf-8", "replace")


def doc_pages(index: str) -> list[str]:
    """The model pages ``llms.txt`` lists (``/market/...md``)."""
    return sorted(set(re.findall(r"https://docs\.kie\.ai/market/[^\s)]+?\.md", index)))


def _family(text: str) -> str:
    return next(iter(re.findall(r"[a-z]+", text.lower())), "")


def pages_for(slug: str, pages: list[str]) -> list[str]:
    """Docs pages that may document ``slug``, likeliest first: same vendor folder, most shared words."""
    family = _family(slug)
    words = set(re.findall(r"[a-z0-9]+", slug.lower()))
    mine = [p for p in pages if _family(p.split("/market/", 1)[1]) == family]
    return sorted(mine, key=lambda p: (-len(words & set(re.findall(r"[a-z0-9]+", p.lower()))), p))


def input_schema(slug: str) -> dict | None:
    """Kie's input schema for ``slug``, read from the docs page whose createTask names it."""
    if slug in _SCHEMAS:
        return _SCHEMAS[slug]
    if "index" not in _PAGES:
        _PAGES["index"] = _get(KIE_DOCS_INDEX)
    found = None
    for url in pages_for(slug, doc_pages(_PAGES["index"])):
        if url not in _PAGES:
            _PAGES[url] = _get(url)
        parsed = openapi_schema(_PAGES[url])
        if parsed and slug in parsed[0]:
            found = parsed[1]
            break
    _SCHEMAS[slug] = found
    return found


def price_table() -> list[dict]:
    """Kie's public price list (no key): one row per model, mode and resolution."""
    rows, page = [], 1
    while True:
        body = json.dumps({"pageNum": page, "pageSize": PRICE_PAGE_SIZE}).encode()
        reply = json.loads(clip._retry(lambda body=body: clip._fetch(KIE_PRICES, headers={"Content-Type": "application/json"}, data=body)))
        if reply.get("code") != 200 or not isinstance(reply.get("data"), dict):  # noqa: PLR2004
            raise ValueError(f"kie price table: code {reply.get('code')}")
        rows += reply["data"].get("records") or []
        if page >= int(reply["data"].get("pages") or 1):
            return rows
        page += 1


def slug_of(row: dict) -> str:
    """The Kie model id a price row is for (its page anchor's ``model=``)."""
    query = urllib.parse.urlsplit(str(row.get("anchor") or "")).query
    return (urllib.parse.parse_qs(query).get("model") or [""])[0]


# --- shaping and price ------------------------------------------------------------------------


def kie_inputs(schema: dict, seconds: float, image_url: str, *, hints: tuple = ()) -> dict:
    """The ``input`` a product sends this Kie model: the fal shaping rules under Kie's key
    names, then each other required input: its schema default; else the enum value the model's
    own name picks (``hints``: "Kling 3.0 Pro" sends ``mode: "pro"``); else off for a switch.
    ``Refused`` when none fits (the board cannot know what a product would send)."""
    props = schema["properties"]
    out = clip.shape(props, seconds, image_url, image_keys=IMAGE_KEYS, audio_keys=(*clip._AUDIO_KEYS, "sound"))
    words = {str(h).lower() for h in hints}
    for key in schema.get("required") or []:
        if key in out or key == "prompt":
            continue
        prop = props.get(key) if isinstance(props.get(key), dict) else {}
        named = [v for v in prop.get("enum") or [] if str(v).lower() in words]
        if "default" in prop:
            out[key] = prop["default"]
        elif named:
            out[key] = named[0]
        elif prop.get("type") == "boolean":
            out[key] = False
        else:
            raise clip.Refused(f"unfillable_input:{key}")
    return out


def hints(name: str) -> tuple:
    """The words of a model's name that may pick a required enum (``kie_inputs``)."""
    return tuple(clip._tokens(name or ""))


def _word(text: str, word: str) -> bool:
    return re.search(rf"(?<![0-9a-z]){re.escape(word)}(?![0-9a-z])", text) is not None


def clip_usd(rows: list[dict], slug: str, payload: dict, seconds: float) -> float | None:
    """Kie's list price for the clip ``payload`` asks for, or None when no row prices it.

    Rows for the model narrow to the payload's resolution, audio and (per-video rows) length
    when any row names them; where several still fit, the dearest counts, so a Kie offer is
    boarded only when even its dearest matching price beats fal.
    """
    rows = [r for r in rows if slug_of(r) == slug and r.get("creditUnit") in {"per second", "per video"}]
    rows = [r for r in rows if "with video input" not in str(r.get("modelDescription", "")).lower()]
    text = {id(r): str(r.get("modelDescription", "")).lower() for r in rows}
    if (res := payload.get("resolution")) is not None:
        rows = [r for r in rows if _word(text[id(r)], str(res).lower())] or rows
    if any("audio" in text[id(r)] for r in rows):
        audio = any(payload.get(k) is True for k in (*clip._AUDIO_KEYS, "sound"))
        with_audio = [r for r in rows if re.search(r"with (native )?audio", text[id(r)])]
        without = [r for r in rows if re.search(r"(no|without) (native )?audio", text[id(r)])]
        rows = (with_audio if audio else without) or rows
    try:
        length = float(payload.get("duration") or seconds)
    except (TypeError, ValueError):
        length = float(seconds)
    prices = []
    for row in rows:
        try:
            usd = float(row["usdPrice"])
        except (KeyError, TypeError, ValueError):
            continue
        if row["creditUnit"] == "per second":
            prices.append(usd * length)
            continue
        named = [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)s\b", text[id(row)])]
        if not named or length in named:
            prices.append(usd)
    return round(max(prices), 6) if prices else None


#: fal list-price units that price one clip whatever its length.
PER_CLIP_UNITS = {"video", "videos", "generation", "generations", "clip", "clips", "request", "requests"}


def fal_clip_usd(row: dict | None, seconds: float) -> float | None:
    """The model's fal price per clip, from its fal list price (the board's key cannot read
    fal bills). Conservative: a per-second price counts only the board's ``seconds`` (fal's own
    request is never shorter), and a unit that does not say per second, minute or clip
    ("credits", "units") gives None, so no Kie offer is boarded against a guess."""
    price = (row or {}).get("list_price") or {}
    unit, usd = str(price.get("unit") or "").strip().lower(), price.get("unit_price")
    if not isinstance(usd, int | float) or isinstance(usd, bool):
        return None
    if unit in {"second", "seconds"}:
        return round(usd * seconds, 6)
    if unit in {"minute", "minutes"}:
        return round(usd * seconds / 60, 6)
    return float(usd) if unit in PER_CLIP_UNITS else None


def list_price(candidate: dict) -> dict | None:
    """The row's ``list_price``: Kie's list price per clip (the board's request)."""
    usd = candidate.get("kie_clip_usd")
    return {"unit_price": usd, "unit": "clip", "currency": "USD"} if usd is not None else None


def _spelled(slug: str) -> str:
    """Kie writes versions with dashes (``wan/2-7``, ``seedance-2-5``): read them as ``2.7``."""
    return re.sub(r"(?<=\d)-(?=\d)", ".", slug)


def match(arena_name: str, organization: str, slugs: list[str], fal_endpoint: str = "") -> str | None:
    """The Kie model that serves an arena model, or None: the board's strict join, and no word
    in Kie's id beyond the model's name, its maker and its fal endpoint's words, so a sibling
    ("kling-3.0-omni" for "Kling 3.0 Pro", a "turbo" or "extend" variant) never takes its rank."""
    spelled = {_spelled(s): s for s in slugs}
    hit = clip.match_endpoint(arena_name, organization, [{"endpoint": e, "name": None} for e in spelled])
    if hit is None:
        return None
    allowed = {*clip._tokens(arena_name), *clip._tokens(organization or ""), *clip._tokens(fal_endpoint.replace("/", " "))}
    extra = [w for w in clip._tokens(hit.replace("/", " ")) if w not in allowed and w not in {"image", "to", "video", "i2v"}]
    return None if extra else spelled[hit]


def candidates(found: list[dict], results: dict, *, seconds: float, prices: list[dict] | None = None) -> list[dict]:
    """Each fal candidate's Kie offer that is worth measuring (D8): Kie serves the same model
    (the strict arena-name join), its schema takes a still and the board's clip, and Kie's
    list price for that clip is below the model's fal list price per clip."""
    rows = price_table() if prices is None else prices
    slugs = sorted({slug_of(r) for r in rows if r.get("interfaceType") == "video"} - {""})
    fal_rows = {r["endpoint"]: r for r in results.get("models", []) if r.get("host", "fal") == "fal"}
    out, taken = [], set()
    for candidate in found:
        if candidate.get("host", "fal") != "fal":
            continue
        slug = match(candidate["arena_name"], candidate.get("organization") or "", slugs, candidate["endpoint"])
        if not slug or slug in taken:
            continue
        fal_usd = fal_clip_usd(fal_rows.get(candidate["endpoint"]), seconds)
        schema = input_schema(slug) if fal_usd is not None else None
        if schema is None:
            continue
        try:
            payload = kie_inputs(schema, seconds, "https://example.com/still.png", hints=hints(candidate["arena_name"]))
        except clip.Refused:
            continue
        kie_usd = clip_usd(rows, slug, payload, seconds)
        if kie_usd is None or kie_usd >= fal_usd:
            continue
        taken.add(slug)
        out.append({**candidate, "endpoint": slug, "host": "kie", "fal_endpoint": candidate["endpoint"], "kie_clip_usd": kie_usd, "fal_clip_usd": fal_usd})
    return out


# --- a task -----------------------------------------------------------------------------------


def _headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _refusal(message: object) -> bool:
    text = str(message or "").lower()
    return any(word in text for word in REFUSAL_WORDS)


def _create(key: str, model: str, payload: dict) -> str:
    """One createTask. Retried only on codes that mean Kie did not accept the task."""
    body = json.dumps({"model": model, "input": payload}).encode()
    for wait in (*SUBMIT_WAITS_S, None):
        reply = json.loads(clip._fetch(f"{KIE_JOBS}/createTask", headers=_headers(key), data=body))
        code = reply.get("code")
        if code == 200 and (reply.get("data") or {}).get("taskId"):  # noqa: PLR2004
            return reply["data"]["taskId"]
        if code in CREATE_BUSY and wait is not None:
            time.sleep(wait)
            continue
        if _refusal(reply.get("msg")):
            raise clip.Refused(f"kie_{code}")
        raise RuntimeError(f"kie createTask code {code}: {reply.get('msg')}")  # ours: an error
    raise AssertionError("unreachable")


def run(key: str, model: str, payload: dict, *, timeout: float, task: dict | None = None) -> dict:
    """createTask, then poll recordInfo; the parsed ``resultJson``. ``Refused`` when Kie's
    moderation turns the clip down; any other failure is an error (retried next run).

    ``task`` gets the task id, the wall time, ``ok``, and the bill (credits x $0.005) whenever
    Kie reports the task finished, failed tasks included.
    """
    started = time.monotonic()
    try:
        task_id = _create(key, model, payload)
        if task is not None:
            task["task_id"] = task_id
        url = f"{KIE_JOBS}/recordInfo?taskId={urllib.parse.quote(task_id)}"
        deadline, cap = None, started + 4 * timeout  # the clock starts when Kie starts generating
        while True:
            reply = json.loads(clip._retry(lambda: clip._fetch(url, headers=_headers(key))))
            data = reply.get("data") or {}
            if reply.get("code") != 200:  # noqa: PLR2004
                if reply.get("code") not in POLL_BUSY:
                    raise RuntimeError(f"kie recordInfo code {reply.get('code')}: {reply.get('msg')}")
            elif data.get("state") in {"success", "fail"}:
                if task is not None and isinstance(data.get("creditsConsumed"), int | float):
                    task["usd"] = round(data["creditsConsumed"] * USD_PER_CREDIT, 6)
                if data["state"] == "fail":
                    if _refusal(data.get("failMsg")):
                        raise clip.Refused(f"kie_fail:{data.get('failCode')}")
                    raise RuntimeError(f"kie task failed {data.get('failCode')}: {data.get('failMsg')}")
                result = json.loads(data.get("resultJson") or "{}")
                if task is not None:
                    task["ok"] = True
                return result
            elif data.get("state") == "generating" and deadline is None:
                deadline = time.monotonic() + timeout
            now = time.monotonic()
            if (deadline is not None and now > deadline) or now > cap:
                raise TimeoutError(f"{model} on Kie ran past {timeout} s")
            time.sleep(clip.POLL_SECONDS)
    finally:
        if task is not None:
            task["wall_s"] = round(time.monotonic() - started, 1)


def video_url(result: dict) -> str:
    urls = result.get("resultUrls") if isinstance(result, dict) else None
    if not urls or not isinstance(urls[0], str):
        raise clip.Refused("no_video")
    return urls[0]

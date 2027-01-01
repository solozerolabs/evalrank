"""Only the newest version of a model line gets a paid test.

A line is one tier of one maker: a fast or small tier is not an older version of the big one. The
list of lines is public and refreshed daily. It records which version took the place of which, when,
and where that is written, renamed lines included. Every harness that pays for a test of a model
passes its candidates through :func:`only` before the first paid call.

A model nobody has placed yet is left out with that reason, and is taken once the list has it. When
the list cannot be read, the run stops: nothing is tested on a guess.

    python3 boards/newest.py bytedance/seedance-2.5 kie:kling/v2-1-pro
"""

from __future__ import annotations

import http.client
import json
import sys
import urllib.request
from collections.abc import Callable, Iterable

URL = "https://api.syndai.ai/v1/boards/model-lines/results.json"


def read() -> dict[str, dict]:
    """Every listed id -> its place. Ids: OpenRouter's, a fal endpoint, or ``kie:<model>``."""
    try:
        request = urllib.request.Request(URL, headers={"User-Agent": "evalrank-board"})
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed https host
            models = json.loads(response.read())["models"]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"error: the list of newest models could not be read ({type(exc).__name__}: {exc})") from exc
    if not isinstance(models, dict) or not models:
        raise SystemExit("error: the list of newest models is empty")
    return models


def why_not(model: str, models: dict[str, dict]) -> str | None:
    """Why ``model`` may not be tested; None when it is the newest of its line."""
    if (placed := models.get(model)) is None:
        return "not known yet to be the newest of its line"
    newer = placed.get("replaced_by")
    if newer is None:
        return None
    seen = {model}
    while newer not in seen and (after := (models.get(newer) or {}).get("replaced_by")):
        seen.add(newer)
        newer = after
    return f"outdated: {newer} took its place (recorded {placed.get('decided_on')}, {placed.get('source')})"


def only(found: Iterable, *, key: Callable[..., str]) -> list:
    """The newest versions among ``found``; the reason for each one left out goes to stderr."""
    models, kept = read(), []
    for one in found:
        if (why := why_not(key(one), models)) is None:
            kept.append(one)
        else:
            print(f"{key(one)}: not tested, {why}", file=sys.stderr)
    return kept


if __name__ == "__main__":
    LINES = read()
    for name in sys.argv[1:]:
        print(f"{name}: {why_not(name, LINES) or 'the newest of its line'}")

"""Reranking board: every reranker OpenRouter serves, on a knowledge base's own search candidates.

Each item (``items.json``) is an owner's question with the candidate passages a real knowledge
search handed its reranker, in the search's fused order, and which of them belong to the note the
question is about, plus the embedding's own order of them (``dense``). A reranker scores every
item's candidates through OpenRouter's rerank API, and the search serves its order fused with the
embedding's by reciprocal rank (``BLEND_K``): a cross-encoder alone loses paraphrases and
Japanese that the embedding finds, so a hybrid search never serves it alone. The item scores
nDCG@10 (linear gain, binary relevance) of that served order. A call that fails or takes longer
than ``TIMEOUT_S`` scores the fused order instead: what the search serves when its reranker does
not answer in time. The board metric is ``rerank_ndcg_at_10``, the mean over items: a unit
interval, higher is better. ``alone`` is the reranker's own order's score, and ``baseline`` the
fused order's, so a row's lift is ``score - baseline``.

    OPENROUTER_API_KEY=... python3 harness.py run --results results.json
    python3 harness.py candidates
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import newest  # noqa: E402 - boards/newest.py

HERE = Path(__file__).resolve().parent
ITEMS = HERE / "items.json"
API = "https://openrouter.ai/api/v1"
CATALOG = f"{API}/models?output_modalities=rerank"
HARNESS_VERSION = "1"
K = 10
#: The reciprocal-rank constant the search fuses the reranker's order with the embedding's by.
BLEND_K = 5
#: An interactive search waits this long for its reranker, then serves its fused order.
TIMEOUT_S = 2.0
#: More than this share of failed calls (not timeouts) leaves a row unjudged (excluded).
MAX_ERROR_SHARE = 0.1
STAMP = "%Y-%m-%dT%H:%M:%SZ"


def items() -> dict:
    return json.loads(ITEMS.read_text(encoding="utf-8"))


def item_set_sha256(spec: dict) -> str:
    body = {"passages": spec["passages"], "items": spec["items"]}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def ndcg(order: list[int], relevant: list[int], k: int = K) -> float:
    """nDCG@k of ``order`` (candidate positions, best first) with binary ``relevant`` positions."""
    wanted = set(relevant)
    dcg = sum(1 / math.log2(rank + 2) for rank, i in enumerate(order[:k]) if i in wanted)
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(k, len(wanted))))
    return round(dcg / ideal, 4) if ideal else 0.0


def reranked(scores: list[float]) -> list[int]:
    """Candidate positions best first; a tie keeps the fused order."""
    return sorted(range(len(scores)), key=lambda i: (-scores[i], i))


def blended(scores: list[float], dense: list[int]) -> list[int]:
    """The served order: the reranker's and the embedding's orders fused by reciprocal rank."""
    fused = dict.fromkeys(range(len(scores)), 0.0)
    for ranking in (reranked(scores), dense):
        for rank, i in enumerate(ranking, start=1):
            fused[i] += 1 / (BLEND_K + rank)
    return sorted(fused, key=lambda i: (-fused[i], i))


def candidates(key: str | None = None) -> list[str]:
    """Every rerank model OpenRouter serves, ``:free`` ids out (rate-limited, may train)."""
    req = urllib.request.Request(CATALOG, headers={"Authorization": f"Bearer {key}"} if key else {})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed https host
        data = json.loads(resp.read()).get("data") or []
    return sorted(str(m["id"]) for m in data if isinstance(m, dict) and m.get("id") and not str(m["id"]).endswith(":free"))


def rerank(key: str, model: str, query: str, documents: list[str]) -> tuple[list[float], float]:
    """One score per document, in order, and the call's wall seconds; raises on a failed call."""
    body = {"model": model, "query": query, "documents": documents, "top_n": len(documents)}
    req = urllib.request.Request(
        f"{API}/rerank",
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    start = time.monotonic()
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed https host
        answer = json.loads(resp.read())
    seconds = time.monotonic() - start
    scores: list[float | None] = [None] * len(documents)
    for row in answer.get("results") or []:
        scores[int(row["index"])] = float(row["relevance_score"])
    if any(s is None for s in scores):
        raise ValueError("a document came back without a score")
    return scores, seconds  # type: ignore[return-value]


def score_item(key: str, model: str, item: dict, passages: list[str]) -> dict:
    fused = list(range(len(item["candidates"])))
    documents = [passages[i] for i in item["candidates"]]
    row = {"id": item["id"]}
    try:
        scores, seconds = rerank(key, model, item["query"], documents)
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError) as exc:
        code = f"http_{exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
        return {**row, "ndcg": ndcg(fused, item["relevant"]), "code": code}
    row["seconds"] = round(seconds, 3)
    row["alone"] = ndcg(reranked(scores), item["relevant"])
    if seconds > TIMEOUT_S:
        return {**row, "ndcg": ndcg(fused, item["relevant"]), "code": "timeout"}
    return {**row, "ndcg": ndcg(blended(scores, item["dense"]), item["relevant"])}


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def summarize(model: str, spec: dict, rows: list[dict]) -> dict:
    kinds: dict[str, list[float]] = defaultdict(list)
    langs: dict[str, list[float]] = defaultdict(list)
    for item, row in zip(spec["items"], rows, strict=True):
        kinds[item["kind"]].append(row["ndcg"])
        langs[item["lang"]].append(row["ndcg"])
    errors = sum(1 for r in rows if r.get("code") not in (None, "timeout"))
    timeouts = sum(1 for r in rows if r.get("code") == "timeout")
    seconds = sorted(r["seconds"] for r in rows if "seconds" in r)
    return {
        "model": model,
        "score": _mean([r["ndcg"] for r in rows]),
        "alone": _mean([r["alone"] for r in rows if "alone" in r]),
        "items": len(rows),
        "errors": errors,
        "timeouts": timeouts,
        "excluded": errors > MAX_ERROR_SHARE * len(rows),
        "seconds_p50": round(statistics.median(seconds), 3) if seconds else None,
        "seconds_p95": round(seconds[min(len(seconds) - 1, math.ceil(0.95 * len(seconds)) - 1)], 3) if seconds else None,
        "kinds": {k: _mean(v) for k, v in sorted(kinds.items())},
        "langs": {k: _mean(v) for k, v in sorted(langs.items())},
        "scored_at": datetime.now(UTC).strftime(STAMP),
        "item_results": rows,
    }


def score_model(key: str, model: str, spec: dict, *, concurrency: int) -> dict:
    with concurrent.futures.ThreadPoolExecutor(concurrency) as pool:
        rows = list(pool.map(lambda item: score_item(key, model, item, spec["passages"]), spec["items"]))
    return summarize(model, spec, rows)


def baseline(spec: dict) -> float:
    return _mean([ndcg(list(range(len(i["candidates"]))), i["relevant"]) for i in spec["items"]])


def empty_results() -> dict:
    spec = items()
    return {
        "object": "evalrank_reranking_board",
        "schema_version": "1",
        "harness_version": HARNESS_VERSION,
        "metric": "rerank_ndcg_at_10",
        "metric_direction": "higher",
        "k": K,
        "blend_k": BLEND_K,
        "timeout_s": TIMEOUT_S,
        "item_set_sha256": item_set_sha256(spec),
        "baseline": baseline(spec),
        "datasets": [{
            "dataset_id": "evalrank-reranking",
            "url": "boards/reranking/items.json",
            "sha256": hashlib.sha256(ITEMS.read_bytes()).hexdigest(),
            "license": spec["license"],
            "attribution": spec["attribution"],
            "items": len(spec["items"]),
        }],
        "updated_at": None,
        "models": [],
    }


IDENTITY = ("item_set_sha256", "harness_version", "k", "blend_k", "timeout_s")


def load_results(path: Path) -> dict:
    fresh = empty_results()
    if not path.exists():
        return fresh
    current = json.loads(path.read_text(encoding="utf-8"))
    return current if all(current.get(key) == fresh[key] for key in IDENTITY) else fresh


def merge(results: dict, rows: list[dict], served: list[str]) -> dict:
    """This run's rows over the last run's; a model OpenRouter no longer serves leaves the board."""
    by_model = {r["model"]: r for r in results["models"] if r["model"] in served}
    by_model.update({r["model"]: r for r in rows})
    models = sorted(by_model.values(), key=lambda r: (r["excluded"], -r["score"], r["model"]))
    return {**results, "models": models, "updated_at": datetime.now(UTC).strftime(STAMP)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="score every served reranker (a full run is about $2)")
    run.add_argument("--results", type=Path, required=True)
    run.add_argument("--model", action="append", help="only these models (default: every served one)")
    run.add_argument("--concurrency", type=int, default=4)
    sub.add_parser("candidates")
    args = parser.parse_args(argv)
    key = os.environ.get("OPENROUTER_API_KEY", "")
    served = candidates(key or None)
    if args.command == "candidates":
        print("\n".join(served))
        return 0
    if not key:
        print("error: OPENROUTER_API_KEY must be set", file=sys.stderr)
        return 2
    spec = items()
    results = load_results(args.results)
    for model in newest.only(args.model or served, key=str):
        try:
            row = score_model(key, model, spec, concurrency=args.concurrency)
        except Exception as exc:  # noqa: BLE001 - one model's failure never stops the run
            print(f"{model}: failed ({type(exc).__name__}: {exc}); not recorded", file=sys.stderr)
            continue
        results = merge(results, [row], served)
        args.results.write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{model}: ndcg@10={row['score']} alone={row['alone']} (baseline {results['baseline']}) errors={row['errors']} timeouts={row['timeouts']} p50={row['seconds_p50']}s", file=sys.stderr)
    print(f"{len(results['models'])} rerankers on the board", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

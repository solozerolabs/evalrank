# Reranking board

An open EvalRank board that ranks **rerankers** on the job a knowledge search gives them: put the
passage that answers an owner's question at the top of the results. It is the only family of the
`reranking` cell (`catalog/manifest.json`, family `evalrank-reranking`).

No public source fits (checked 2026-12-09): MTEB's results repository scores none of the
rerankers OpenRouter serves (only open-weight cross-encoders, on image-document tasks);
Agentset's board is HTML-only GPT-judged Elo for 6 of 13 and misses Cohere Rerank 5 and MongoDB
rerank-3; AIMultiple covers one behind a paywall; vendor posts use their own suites and metrics.
Public IR sets (BEIR, MS MARCO) are in the vendors' training data and mostly non-commercial or
share-alike. So EvalRank runs this board itself, on synthetic data no vendor has seen.

## Method

- **Items** (`items.json`, 180): an owner's questions about a synthetic business's knowledge
  base (Rosa's Bakery: 58 notes with invented staff, suppliers, prices and equipment, written for
  EvalRank). 80 direct, 60 paraphrase (no shared content word with the answer), 20
  multi-fact over long notes, 12 about web clips carrying a planted instruction, 4 multi-hop, 4
  conflicting versions; 8 in Japanese.
- **Candidates:** exactly what a real knowledge search handed its reranker for that question:
  the passages nearest it (`qwen/qwen3-embedding-8b`), the ones holding all its words and the
  ones holding any (30 each, deduplicated, 42 to 56 per item, each passage at most 1,536 bytes
  with its heading), in the search's fused order. `dense` is the embedding's own order of them.
  A candidate is relevant when it is a passage of the note the question is about (a conflict's
  newer note; both notes of a multi-hop). The set is frozen; `item_set_sha256` names it.
- **Rerankers:** discovered every run, with no hand list: every model in OpenRouter's
  rerank catalogue (`/api/v1/models?output_modalities=rerank`). `:free` ids are out
  (rate-limited, and they may train on the text). `python3 harness.py candidates` prints them.
- **Request:** OpenRouter's `/api/v1/rerank` with the question, every candidate and `top_n` set
  to all of them.
- **Score:** the search serves the reranker's order fused with the embedding's by reciprocal
  rank (k = 5): a cross-encoder alone loses paraphrases and Japanese the embedding finds, so a
  hybrid search never serves it alone. An item scores nDCG@10 (linear gain, binary relevance)
  of that served order. A call that fails or takes longer than 2 s scores the fused order
  instead, which is what the search serves when its reranker does not answer in time. The board
  metric is `rerank_ndcg_at_10`, the mean over items: a unit interval, higher is better.
  `alone` is the reranker's own order's score; `baseline` is the fused order's, so a row's lift
  is `score - baseline`. Per-kind and per-language means and p50/p95 seconds per call sit beside it.
- **Errors:** a row with more than 10% failed calls (timeouts are not failures) is published
  with `excluded: true`, never ranked.
- **Identity:** `results.json` records the item-set digest, the harness version, k, the fusion
  constant and the timeout; a change to any of them starts a new board.

## Refresh

`.github/workflows/reranking-board.yml` runs by hand for now; its weekly run is paused until a model is scored only once. A run re-scores every reranker OpenRouter
serves (about $2 a run): a new one joins, one OpenRouter stops serving leaves, and a silently
changed model shows. It needs the `OPENROUTER_API_KEY` repository secret.

The items are regenerated (a new board) only when the search they come from changes, from the
fixture's source repository: `make knowledge-eval KNOWLEDGE_EVAL_ARGS='--board-items <this dir>/items.json'`.

## License

The harness, the items and the results are EvalRank's own, Apache-2.0.

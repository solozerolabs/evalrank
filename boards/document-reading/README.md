# Document-reading board

An open EvalRank board that ranks **vision models on reading a document page**: one chat call
turns a scanned or photographed page into markdown. It is the only family of the
`document-reading` cell (`catalog/manifest.json`, family `evalrank-document-reading`).

The public OCR leaderboards (OmniDocBench, olmOCR-Bench) rank dedicated document parsers and a few
frontier models, not every model a router sells, and none publishes the billed cost per page.
Router price tables miss it too: a page is an image, and vendors turn the same page into anywhere
from a few hundred to a few thousand tokens. So EvalRank runs this board itself and publishes the bill.

## Method

- **Pages** (`items.json`, 64):
  - 40 English [OmniDocBench](https://huggingface.co/datasets/opendatalab/OmniDocBench) pages
    (Apache-2.0, opendatalab), 6 each of academic papers, books, colorful textbooks, exam papers,
    magazines and slides, plus 4 newspapers. Pages are picked by a fixed rule
    (`build_dataset.py`): first by the sha256 of the file name among the pages whose reference
    runs 300 to 6,000 characters and that have no figure or masked region. A figure's own text
    (axes, labels) has no reference, so it would count against a model that reads it.
  - 12 pages EvalRank renders with Pillow from known text (`pages/`, Apache-2.0):
    - 5 receipts: flat scans, faded thermal paper and phone photos, one with its tax and total under
      a water stain;
    - 3 ruled bank and card statements;
    - 3 handwritten notes;
    - 1 expense form with blank fields.

    The stain and the blanks have nothing to read, so a number there is invented.

    The photos are tilted in perspective on a desk, shaded, blurred and recompressed as JPEG.
  - 12 real phone photos of receipts (`receipt_photo`) from the test split of
    [CORD v2](https://huggingface.co/datasets/naver-clova-ix/cord-v2) (CC-BY-4.0, NAVER Clova),
    picked by hand for how phone photos go wrong: a hand's shadow, dim rooms, glare, a green cast,
    crumpled and curled paper, a receipt held small in a big frame. They are Indonesian shop
    receipts: item names, prices and totals in Latin script. CORD blurs the shop's name and address,
    so the visible text is the annotated text; rows whose printed text is left unannotated (a
    border print, an unblurred header) are not picked.
- **Request:** the fixed transcription prompt `PROMPT`, published here (copy every word verbatim as markdown, tables as
  markdown tables), one page per call, `max_tokens` 4096, reasoning off where the model allows it,
  and one provider per model. The first page goes out on OpenRouter's default routing; every page is
  then pinned to the host that served it (`provider.order`, `allow_fallbacks: false`), so the row's
  price is one host's price.
  - A photo is sent as JPEG at up to 2048 px.
  - A PDF-like page is sent as PNG at 150 dpi: OmniDocBench scans are scaled to fit 1754 px.
- **Reference:** an OmniDocBench page's reference is built at run time from its layout annotations
  in reading order: text blocks, titles, captions, tables and display formulas. Headers, footers
  and page numbers are included, because the prompt asks for every word. The page images and the
  annotations are fetched from a pinned revision and checked against their sha256. Neither is
  republished here. A CORD photo's reference is its annotated words, one line per printed row,
  rows top to bottom and words left to right; the photo and its annotations are read from the
  split's parquet file at a pinned revision, checked against their sha256, and never republished.
- **Score:** reply and reference are normalized first (`normalize`):
  - removed: markdown and HTML markup, table rules, math delimiters, LaTeX style commands, braces
    and every whitespace;
  - kept: case, digits and punctuation.

  So `N_{2}O`, `N₂O` and `N2O` read the same, and so do a markdown table and an HTML table. A page
  scores 1 − Levenshtein distance ÷ the longer length. A failed page scores 0. The board metric is
  `read_score`, the mean over every page attempted: a unit interval, higher is better.
- **Beside it:**
  - `by_type` and `by_type_n`: the mean per page type and its page count.
  - `read_score_ci`: a seeded 95% bootstrap interval that resamples pages within each type. Rows
    whose intervals overlap are a tie, not a ranking.
  - `hallucination_rate`: the share of numbers of two or more digits in the replies that appear
    nowhere on the page (separators ignored). This counts a filled-in blank, a total read through
    the stain and a misread digit. On a receipt, an invented number is worse than a missing one.
  - `field_score`: the share of key fields read exactly on EvalRank's pages and the CORD photos'
    totals (as annotated; one photo whose annotation differs from the print has none). These are the totals,
    dates, account numbers and amounts a user acts on; one wrong digit barely moves `read_score`.
  - `truncated`: pages that hit the token limit. They are scored as returned.
  - `scored_at`, at the top level and on each row: when it was scored.
  - `provider`: the pinned host.
- **Errors:** a failed call or an empty reply scores 0 and counts in `errors`, out of
  `pages_attempted`; `pages_scored` are the pages answered. A row with more than 5% failed pages is
  published with `excluded: true`, never ranked, and retried (3 runs in all).
- **Price:** `usd_per_page` is what OpenRouter billed (`usage.cost`) divided by the pages answered:
  the bill, never a list price. When a call runs on a provider key the account brought (BYOK), the
  provider's bill is added (`cost_details.upstream_inference_cost`). `p50_latency_s` is the median wall time of a call.
- **Identity:** `results.json` records `item_set_sha256` (the page ids, types, image digests, fields,
  prompt and limits), the harness version and the sha256 of `items.json`. A change to any of them
  starts a new board.

## Candidates

Discovered every run from OpenRouter's `/models`, with no hand list. A model is a candidate if it:

- takes an image and returns text;
- is priced at most $0.50 per million prompt tokens and $2 per million completion tokens;
- was released within 365 days;
- can answer with reasoning off.

Models are scored cheapest first until the run's budget is billed. Left out, and why:

- **Premium models.** Kept out so that a run stays near $3.
- **Models with mandatory reasoning.** They cannot read a page with reasoning off, and their hidden
  thinking eats the 4096-token reply.
- **`:free` and other routing variants.** They repeat a model.

`python3 harness.py candidates` prints the current list.

## Limits

- English only, apart from the CORD receipts' Indonesian item names. OmniDocBench's Chinese pages
  are left out until a reader needs them.
- The 12 real photos are all short receipts from one country's shops, and CORD's annotations have
  the odd slip (a misread word, a row split in two), which costs every model the same few
  characters. Photos of long documents (a lease, a form, a letter) are not covered yet.
- OmniDocBench and CORD are public, so a model may have seen their pages. EvalRank's own pages were rendered
  for this board, not taken from a public benchmark, but their text is public here too, so a model
  trained after they were published may have seen them.
- 64 pages separate models only coarsely. Read `read_score_ci` before calling a winner.

## Refresh

`.github/workflows/document-reading-board.yml` runs by hand for now; its weekly run is paused until a model is scored only once. It scores, cheapest first:

1. models OpenRouter added since the last run;
2. an excluded row's retry;
3. rows older than 28 days, since the providers behind an id drift.

It stops when $3 is billed. It needs the `OPENROUTER_API_KEY` repository secret and installs Pillow,
which scales the pages, and pyarrow, which reads CORD's parquet file.

## Rebuild the pages

`python3 build_dataset.py` needs Pillow and pyarrow. It downloads the pinned OmniDocBench
annotations and pages, CORD's test split (234 MB), plus three OFL fonts from a pinned `google/fonts` commit, and rewrites `items.json` and `pages/`.
Rendering is seeded per page, so the same Pillow version gives the same bytes.

## Rights

- The harness, `items.json` and `pages/` are Apache-2.0.
- OmniDocBench pages and annotations are Apache-2.0 (opendatalab, [paper](https://arxiv.org/abs/2412.07626)). They are attributed in
  every result and never republished here.
- CORD v2 photos and annotations are CC-BY-4.0 (NAVER Clova, [repository](https://github.com/clovaai/cord), whose README states the licence).
  They are attributed in `items.json` and never republished here.
- `results.json` publishes scores per page, never a model's transcription or a reference.

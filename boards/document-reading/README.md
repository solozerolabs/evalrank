# Document-reading board

An open EvalRank board that ranks **vision models on reading a document page**: one chat call
turns a scanned or photographed page into markdown. It is the only family of the
`document-reading` cell (`catalog/manifest.json`, family `evalrank-document-reading`).

The public OCR leaderboards (OmniDocBench, olmOCR-Bench) rank dedicated document parsers and a few
frontier models, not every model a router sells, and none publishes the billed cost per page.
Router price tables miss it too: a page is an image, and vendors turn the same page into anywhere
from a few hundred to a few thousand tokens. So EvalRank runs this board itself and publishes the bill.

## Method

- **Pages** (`items.json`, 50):
  - 40 English [OmniDocBench](https://huggingface.co/datasets/opendatalab/OmniDocBench) pages
    (Apache-2.0, opendatalab), 6 each of academic papers, books, colorful textbooks, exam papers,
    magazines and slides, plus 4 newspapers. Pages are picked by a fixed rule
    (`build_dataset.py`): first by the sha256 of the file name among the pages whose reference
    runs 300 to 6,000 characters and that have no figure or masked region. A figure's own text
    (axes, labels) has no reference, so it would count against a model that reads it.
  - 10 pages EvalRank renders with Pillow from known text (`pages/`, Apache-2.0):
    - 4 receipts: flat scans, faded thermal paper and phone photos;
    - 3 ruled bank and card statements;
    - 3 handwritten notes.

    The photos are tilted in perspective on a desk, shaded, blurred and recompressed as JPEG.
- **Request:** the product prompt `PROMPT` (copy every word verbatim as markdown, tables as
  markdown tables), one page per call, `max_tokens` 4096, reasoning off where the model allows it,
  and OpenRouter's default routing.
  - A photo is sent as JPEG at up to 2048 px.
  - A PDF-like page is sent as PNG at 150 dpi: OmniDocBench scans are scaled to fit 1754 px.
- **Reference:** an OmniDocBench page's reference is built at run time from its layout annotations
  in reading order: text blocks, titles, captions, tables and display formulas. Headers, footers
  and page numbers are included, because the prompt asks for every word. The page images and the
  annotations are fetched from a pinned revision and checked against their sha256. Neither is
  republished here.
- **Score:** reply and reference are normalized first (`normalize`):
  - removed: markdown and HTML markup, table rules, math delimiters, LaTeX style commands, braces
    and every whitespace;
  - kept: case, digits and punctuation.

  So `N_{2}O`, `N₂O` and `N2O` read the same, and so do a markdown table and an HTML table. A page
  scores 1 − Levenshtein distance ÷ the longer length. The board metric is `read_score`, the mean
  over answered pages: a unit interval, higher is better.
- **Beside it:**
  - `by_type`: the mean per page type.
  - `read_score_ci95`: a seeded bootstrap interval over pages. Rows whose intervals overlap are a
    tie, not a ranking.
  - `field_score`: the share of key fields read exactly on EvalRank's pages. These are the totals,
    dates, account numbers and amounts a user acts on; one wrong digit barely moves `read_score`.
  - `truncated`: pages that hit the token limit. They are scored as returned.
  - `providers`: who served the model.
- **Errors:** a failed call or an empty reply is an error, not a zero. A row with more than 5% failed
  pages is published with `excluded: true`, never ranked, and retried (3 runs in all).
- **Price:** `usd_per_page` is what OpenRouter billed (`usage.cost`) divided by the pages answered:
  the bill, never a list price. `p50_latency_s` is the median wall time of a call.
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

- English only. OmniDocBench's Chinese pages are left out until a reader needs them.
- EvalRank's photographed pages are rendered, not real phone photos. Real photos
  (glare, curl, low light) are the next pages to add.
- OmniDocBench is public, so a model may have seen its pages. `by_type` shows EvalRank's private
  pages beside it.
- 50 pages separate models only coarsely. Read `read_score_ci95` before calling a winner.

## Refresh

`.github/workflows/document-reading-board.yml` runs weekly. It scores, cheapest first:

1. models OpenRouter added since the last run;
2. an excluded row's retry;
3. rows older than 28 days, since the providers behind an id drift.

It stops when $3 is billed. It needs the `OPENROUTER_API_KEY` repository secret and installs Pillow,
which scales the pages.

## Rebuild the pages

`python3 build_dataset.py` needs Pillow. It downloads the pinned OmniDocBench annotations and pages,
plus three OFL fonts from a pinned `google/fonts` commit, and rewrites `items.json` and `pages/`.
Rendering is seeded per page, so the same Pillow version gives the same bytes.

## Rights

- The harness, `items.json` and `pages/` are Apache-2.0.
- OmniDocBench pages and annotations are Apache-2.0 (opendatalab, [paper](https://arxiv.org/abs/2412.07626)). They are attributed in
  every result and never republished here.
- `results.json` publishes scores per page, never a model's transcription or a reference.

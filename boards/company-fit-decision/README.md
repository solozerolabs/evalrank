# Company-fit decision board

An EvalRank board that ranks **models** on one prospecting judgment: from a company's home page,
could it buy what a seller sells? It is the only family of the `company-fit-decision` cell
(`catalog/manifest.json`, family `evalrank-company-fit`).

No public source fits (checked 2026-12-14): sales-intelligence vendors publish no per-model
lead-fit scores, and public classification boards do not test buying intent from a home page.
So EvalRank runs this board itself, on outcomes no model has seen.

## Method

- **Items** (805, private): (seller, company) pairs over 24 sellers from a held-out-customer
  study; the score averages the 22 that gained a later customer (AUC needs one). For each seller, the companies that became its customers after a cutoff date (66 in
  all) and companies that did not, each with its home page as read before the cutoff. Sellers
  span banking, credit unions, developer tools and AI. The items are never published: the
  sellers' customer lists are not ours to share. `item_set_sha256` names the set.
- **Request:** one call per pair. The seller's offer, customers and competitors and the
  company's home page (first 4,000 characters) are sent as fenced data, with the instruction
  "Could this company buy what the seller sells?" and a 0-100 JSON answer. Temperature 0, the
  model's default reasoning effort, routed only to providers that do not train on the text.
  `prompt_sha256` names the instruction.
- **Models:** discovered every run, with no hand list: every OpenRouter text model released in
  the last 365 days at or under $1 per million input tokens and $5 per million output tokens
  (the budget of a call made once per company); `:free`, `:batch` and `~` aliases are out.
- **Score:** `macro_auc`. Per seller, the probability that a later customer scores above a
  company that did not buy (ties count half), averaged over the sellers that have both kinds.
  A unit interval, higher is better, 0.5 is chance. A call that fails after three tries scores
  0.5 (unanswered). `seconds_p50` is the median call time.
- **Errors:** a row with more than 5% unanswered pairs is published with `excluded: true`,
  never ranked.
- **Baselines** (`baselines`, unranked): two decision APIs asked the same question as a
  fits/misfit choice, scored on their probability of "fits": TypeSafe System-One and OpenAI's
  Decisions API (`gpt-6-luna`).
- **Uncertainty:** 66 later customers is a small set. A seller-level bootstrap put a 0.14 lead
  at a 95% interval of about +/-0.13, so rows within about 0.1 are not separated.
- **Identity:** a change to the item set, the instruction or the harness version starts a new
  board.

## Refresh

The board is re-run by its operator when OpenRouter lists new candidates; the run reads the
private items, so it has no public workflow.

## License

The results are EvalRank's own, Apache-2.0.

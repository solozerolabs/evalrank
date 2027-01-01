# Visual preference prediction

This measures a judge's ability to predict a clear human visual preference from two **web screenshots**. It cannot establish interaction quality, native design quality or ability to build an app.

[Datapoint AI, Vibe Design Arena](https://huggingface.co/datasets/datapointai/vibe-design-arena) supplies the screenshots and aggregate votes under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The derived items list retains only app IDs and vote counts in matching order. The harness verifies the pinned screenshot archive before reading it. Only the two images, neutral labels and question reach the model.

Selection excludes duplicate screenshot bytes and keeps pairs whose two-sided exact binomial test against equal preference gives p below 0.05. Sort by SHA-256 of the two lexical IDs joined with a vertical bar and greedily keep pairs without reusing screens. This selects clear cases for evaluation. It does not establish statistical significance across the archive or represent close calls.

Each pair counts once. W requires the preferred physical design in both orders. L indicates the opposite in both. A reversal (R) or abstention (S) earns no win. Historical unresolved judgments (?) also earn no win. Rank by wins divided by all pairs. Failed requests and malformed answers after three attempts invalidate a run for that model. A failed recheck leaves its previous dated record intact.

Run `python3 harness.py --model provider/name` here with DuckDB installed and OPENROUTER_API_KEY set. The job (run by hand for now; the weekly run is paused) samples up to five unscored image-input text models from the live catalog and rechecks one available result on rotation. Model defaults apply. Compare only identical version and digest sets. Small differences on these 27 comparisons are exploratory.

## Independent website appeal comparison

Run `python3 harness.py --calista` to score the [Calista AI comparison dataset](https://github.com/calista-ai/website-aesthetics-datasets/tree/b45fb864e819425f5dbf43023c7c2000484b8822/comparison-based-dataset). The separate rating dataset is excluded. See [Calista's MIT notice](CALISTA-LICENSE). No images, individual votes or session identifiers are republished.

The published sessions contain too few direct votes per pair to establish a majority reliably. Instead we estimate how often each site was preferred across opponents. Use only accepted sessions, discard repeat comparisons and undecided votes, and average within each session before averaging across sessions. Split sessions by the low bit of the first SHA-256 byte of the session ID. Require both halves to favor the same site and require nonoverlapping Wilson bounds using the session means as fractional successes. This is a conservative separation heuristic, not a confidence guarantee. Hash-sort candidate ID pairs and greedily retain disjoint comparisons.

The result measures prediction of aggregate visual appeal on older websites, not direct head-to-head votes or current usability. It shares the two-order scoring rule. R indicates a reversal, S an abstention in either order. Both boards preserve the distinction on refresh. Historical ? results cannot be separated retroactively.

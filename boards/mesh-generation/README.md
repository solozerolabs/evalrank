# Mesh-generation board

An open EvalRank board that ranks **image-to-3D models**: one product photo becomes a textured
3D model (a GLB), the kind a small business shows in a product video or on its site. It is the
only family of the `mesh-generation` cell (`catalog/manifest.json`, family
`evalrank-mesh-generation`).

No public leaderboard ranks these models (checked 2026-12-06): the 3D Arena space on Hugging Face
covers 31 systems and none of the current Tripo, Rodin 2.5, Hi3D v3 or Hunyuan 3.x endpoints, and
no other ranking covers fal's image-to-3d pool. So EvalRank runs this board itself and publishes
every row.

## Method

- **Photos** (10 per model): EvalRank's own generated product photos, sha256-pinned in
  `items.json`: a bottle, a box, a shoe, a mug, a tote bag, a jar, a phone case, a plant pot, a
  candle and a soft toy (the expected hard case). Each names the product and its printed label.
- **Candidates:** discovered every run, with no hand list: every active fal image-to-3d endpoint
  with a commercial license whose input schema takes one image, a polycount input and a safety
  checker. Tencent's open-weight families (territory-bound outputs) and multi-view endpoints are
  out. `python3 harness.py candidates` prints them.
- **Input:** shaped from the endpoint's own fal input schema the way a product sends it
  (`mesh_inputs`): the photo under the key the schema names; the polycount nearest 50k faces the
  schema allows; PBR off and texture on (the renders are toon-shaded, so PBR maps would be
  thrown away); the safety checker on; GLB out.
- **Render:** each GLB is scaled to a unit longest side, stood on the floor and shot from four
  sides a quarter turn apart by `render.mjs` + `render.html`: three.js (pinned in
  `package-lock.json`) in headless Chromium, every material redrawn as a toon material on a
  4-step ramp in a sky-gradient studio with a soft key shadow, the look a product explainer gives
  a model. A baked (unlit) export's emissive texture becomes its colour (Rodin's shaded mode) and a
  mesh with no normals gets computed ones (Hi3D); either drew as a black silhouette before.
- **Panel:** the stylised-clip board's three vision judges each see the photo and the four
  renders and score 0 to 2 each: **shape** (silhouette and parts from every side), **legibility**
  (the judge first copies the label as the best render shows it, letter by letter; a 2 needs every
  letter there and spelt exactly, any slip is at most 1, and a judge unsure between two scores
  gives the lower; for an unprinted product, its surface print) and
  **scale** (proportions match the photo). The panel's score per criterion is the median of the
  judges that answered (at least 2).
- **Board metric:** `mesh_score`, the mean over judged twins of (shape + legibility + scale) / 6;
  a refusal, a failed generation or a file that is not a GLB scores 0. It is a unit interval and
  higher is better. `pass_rate` (twins with a 2 on shape AND legibility) is published beside it;
  a consumer picking one model requires 7 of 10.
- **Errors:** a twin that could not be judged (transport, render or a panel with fewer than two
  answers) is an error, not a fail. A row with more than one error is published with
  `excluded: true`, never ranked, and retried next run (3 runs in all).
- **Price:** each row's `billing.tasks` lists one line per task the host accepted: `{task_id, usd, seconds, wall_s, ok}`. `task_id` is the host's task id (fal's request id). A fal task has `usd: null`: the board's key may run models but not read bills, so a reader with a billing key prices the task by its id (fal's `/v1/models/billing-events`, the sum of `cost_total`). `billed_at` is when the tasks ran; renewal re-runs one twin when no task succeeded or that is old. A model file has no length, so `seconds` is `null`.
- **Identity:** `results.json` records the item-set digest, the prompt digest (judge prompt,
  schema, views, face target and the renderer's files) and the panel. A change to any of them,
  or to `HARNESS_VERSION`, starts a new board.

## Check validation

`python3 harness.py calibrate --glbs <dir>` judges GLBs that already exist
(`<endpoint with / as __>/<photo id>.glb`) and prints one row per endpoint, so the panel's order
can be compared with a person's scores for the very same files; nothing is generated, only judged.

## Refresh

`.github/workflows/mesh-generation-board.yml` runs by hand for now; its weekly run is paused until a model is scored only once. A scheduled run scores only endpoints
fal added since the last run (and retries an excluded row), at most 2, refuses rather than
rescoring every model when the prompt, items, renderer or panel changed, and re-measures one
passer's price (one twin, when its bill is missing or over 28 days old). A quiet week costs $0; a
manual run has no cap. It needs the repository secrets `FAL_API_KEY` (the board's own key) and
`OPENROUTER_API_KEY`; a scheduled run without them fails, so a stale board is never silent.

```sh
npm ci && npx playwright install chromium
FAL_API_KEY=... OPENROUTER_API_KEY=... python3 harness.py run --results results.json
```

## Rights

The scores and photos are EvalRank's own data, published under this repository's Apache-2.0
license. Generated GLB files and renders are not published.

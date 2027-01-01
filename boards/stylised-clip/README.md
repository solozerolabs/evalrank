# Stylised-clip board

An open EvalRank board that ranks **image-to-video models animating a stylised character that
speaks one line**: the short vertical clip a small business drops into a social reel. It feeds
the `video-generation` cell's model-configuration group (`catalog/manifest.json`, family
`evalrank-stylised-clip`), beside LMArena's text-to-video and image-to-video arenas.

The arenas rank general video quality from human votes. They do not catch what breaks this use
(found in bake-offs on 2026-11-14):

- burned-in captions, often misspelled, even when the prompt says "no captions";
- the character changing: an added scarf, new hair, a paper cut-out turned into a realistic
  person;
- a moderation refusal of a clearly stylised puppet as a "likeness of real people";
- a silent clip.

So EvalRank runs this board itself and publishes every row.

## Method

- **Clips** (8 per model): 4 stylised stills (felt puppet, gouache, clay, paper cut-out;
  `stills/`, EvalRank's own images, sha256-pinned in `items.json`) x 2 lines, one calm and one
  exclaimed. Each clip is 5 s, vertical, audio on.
- **Input:** shaped from the endpoint's own fal input schema the way a product sends it:
  - the still under `image_url` or `start_image_url`;
  - aspect `9:16` (or `auto`/`adaptive`, since the still is vertical);
  - the highest `<n>p` resolution offered up to 1080p, in any case (`768P`);
  - a duration raised to the schema's minimum and rounded UP to an allowed length; a clip no
    allowed length covers is refused, never cut short (the same rules as the product's shaping,
    held to it by `tests/fixtures/media_shaping_parity.json`);
  - every audio flag on.

  The prompt is the motion direction, `They say: "<line>"`, and a fixed tail that keeps the
  style and forbids captions.
- **Checks:** a clip passes only if all five pass.
  - **delivered:** fal returned a video. A content-policy refusal or fal's "could not generate"
    fails the clip, and the refusal code is published. Any other failure (a key, a balance, a
    timeout, a request our own shaping got wrong) is an error, never the model's fail.
  - **format:** a portrait frame, an audio track, and at least 4.5 s (`ffprobe`).
  - **line:** `fal-ai/whisper` transcribes the speech within 20% word error of the line.
  - **no text:** a three-vendor vision panel (`anthropic/claude-sonnet-5.5`,
    `google/gemini-3.8-flash`, `openai/gpt-6.1-terra-pro`, low effort) sees the still and one
    frame per second. Text that is not in the still fails the clip on a majority vote.
  - **identity:** the same panel judges whether clothing, accessories, hair, art style or
    realism changed (majority). An animated expression does not count: a mouth opening,
    eyebrows or teeth for an expression, or a gesture.
- **Board metric:** the pass rate over the 8 clips. It is a unit interval and higher is
  better. Each row also publishes per-check pass counts, refusal codes, time to video, fal's
  list price and every clip's result and transcript.
- **Errors:** a clip that could not be judged (transport failure, or fewer than two judges
  answered) is an error, not a fail. A row with more than one error is published with
  `excluded: true`, never ranked, and retried next run.
- **Candidates:** discovered every run, with no hand-kept map. LMArena's `image_to_video`
  board is joined to every active fal image-to-video endpoint by `match_endpoint`: version
  tokens must be equal and every brand word present, so a lookalike (Veo 3 -> Wan 3.0) never
  takes another model's arena rank. The 17 pairs reviewed by hand on 2026-11-14 are its test
  oracle. The board's entity name is the arena name, so a row joins the arena families as one
  model. `python3 harness.py candidates` prints the join.
- **Price:** each row's `billing.tasks` lists one line per task the host accepted: `{task_id, usd, seconds, wall_s, ok}`. `task_id` is the host's task id (fal's request id). A fal task has `usd: null`: the board's key may run models but not read bills, so a reader with a billing key prices the task by its id (fal's `/v1/models/billing-events`, the sum of `cost_total`). A Kie task carries its own bill (`creditsConsumed` x $0.005). `billed_at` is when the tasks ran; renewal re-runs one clip when no task succeeded or that is old.
- **Hosts:** a row says its `host`, `fal` or `kie`. The same model on both is two rows with one
  `model` name (`kie.py`). A model's Kie offer is measured only when Kie's public list price for
  the board's clip is below the model's fal list price per clip (unclear fal units count as no price); otherwise it could never
  lead. Kie's input schema is the OpenAPI block on its docs page; the join to Kie's model id is
  the strict arena join plus no word beyond the model's name, maker and fal endpoint. Kie runs
  only with `KIE_API_KEY` (repo secret `KIE_API_KEY`); without it the board measures fal alone.
  Kie hosts this board only: talking avatars (a person) never go to Kie.
- **Identity:** `results.json` records:
  - the item-set digest (stills, lines and length);
  - the prompt sha256 (prompt tail, judge prompt and schema);
  - the transcriber, the word-error ceiling and the panel.

  A change to any of them, or to `HARNESS_VERSION`, starts a new board.

## Check validation

`python3 harness.py calibrate --sample <jsonl>` runs the post-generation checks on labelled
local clips. On 2026-11-14 the sample was 33 clips from three bake-off rounds (Gemini Omni
Flash, Wan 2.2, 2.6 Flash, 2.7 and 3.0), labelled by eye from contact sheets:

| Check | Agreed |
| --- | --- |
| no text | 31 of 31 (7 clips with burned captions or a speech bubble) |
| line | 31 of 31 (2 silent clips) |
| identity | 20 of 21 |

The one identity miss is a gouache clip whose dark head outline grew into a large dark
shape: the panel read it as the same outline. A single model watching the whole video, before
this method, had missed burned captions. Rerun the calibration whenever the panel or a prompt
changes.

## Refresh

The clip and avatar workflows share a queue because they can use the same billing key and
endpoint. Each paid scoring or repricing batch starts at the next UTC minute. The usage API
reads the half-open window through the next minute after completion. Use a dedicated key
for a concurrent manual run to keep its bill separate.


`.github/workflows/stylised-clip-board.yml` runs by hand for now; its weekly run is paused until a model is scored only once. A scheduled run scores up to two eligible
models in Arena order, including newcomers ranked below an existing passer. It
retries an excluded row up to 3 runs in all, refuses rather than rescoring every model when the
prompt, items or judge panel changed, and re-measures one passer's price (best first, when its
bill is missing or 28 days old; about $1). The best passer renews eight days early to cover
the next weekly interval and one day for readers to pick up the result. A quiet week costs $0.

Scoring exceptions and excluded rows share the three-attempt limit per endpoint and item set.
The board records exceptions in `failed_attempts` without replacing a measurement or refreshing
its date. The workflow saves completed scores and attempt counts before reporting failure.
Use `run --models <endpoint>` with the appropriate results file to retry an exhausted endpoint.

Manual dispatch defaults to just the best passer if due. Select `full_board` for an uncapped
run. Use the manual workflow's `endpoint` input to renew an eligible serving endpoint when it
differs from the board leader. Failed renewals fail the job after saving successful measurements.
It needs the repository secrets `FAL_API_KEY` (the board's own key) and `OPENROUTER_API_KEY`;
a scheduled run without them fails, so a stale board is never silent. A model costs its fal
price for 40 s of video (about $2 to $10) plus a few cents of judging.

Run it locally:

```sh
FAL_API_KEY=... OPENROUTER_API_KEY=... python3 harness.py run --results results.json
```

## Rights

The scores, stills and lines are EvalRank's own data, published under this repository's
Apache-2.0 license. Clips are not published.

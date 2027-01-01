# Talking-avatar board

An open EvalRank board that ranks **audio-driven talking-avatar models**: a still of a stylised
character (or, in the photoreal set below, a person) plus a recorded spoken line becomes a lip-synced vertical clip, the kind a small
business drops into a social reel. It is the only family of the `talking-avatar` cell
(`catalog/manifest.json`, family `evalrank-talking-avatar`).

No public leaderboard ranks these models (checked 2026-11-14): OpenArt Arena's lip-sync board
ranks five prompt-driven video models that make their own speech, with no audio-driven avatar
model and no feed; Artificial Analysis and LMArena have no lip-sync board; one-off blind tests
are not leaderboards. So EvalRank runs this board itself and publishes every row.

What breaks this use (first run, 2026-11-14): Kling's avatar models burn pseudo-Chinese captions
into the frame (3 to 5 of 8 clips each); several models add hair, a scarf or a human face; some
mouths barely move; HeyGen Avatar 4 refuses every stylised still ("No face detected"); MiniMax
H3 Max lip-sync refuses a line under 5 s.

## Method

- **Clips** (8 per model): the stylised-clip board's 4 stills (felt puppet, gouache, clay,
  paper cut-out; sha256-pinned in `items.json`) x 2 recorded lines (`audio/`, one calm with two
  pauses, one exclaimed; sha256-pinned, with their measured speech spans).
- **Candidates:** discovered every run, with no hand list: every active fal image-to-video
  endpoint whose input schema takes one still and one audio file (`image_url` or
  `start_image_url`, and `audio_url` or `target_audio_url`, each a single URL).
  `python3 harness.py candidates` prints them.
- **Input:** shaped from the endpoint's own fal input schema the way a product sends it
  (`avatar_inputs`): the still and the line under the keys the schema names; the motion
  direction plus a fixed style-lock tail under `prompt` or `motion_prompt`, whichever it takes,
  and `motion_expressiveness: less` where offered; `9:16` (or `auto`/`adaptive`)
  when it asks for a frame; the highest `<n>p` resolution up to 1080p; a duration rounded UP to
  cover the line; captions off.
- **Checks:** a clip passes only if all pass.
  - **delivered:** fal returned a video. A content-policy refusal or fal's "could not
    generate" fails the clip and its code is published; any other failure is an error.
  - **format:** a portrait frame, an audio track, and at least the line's length (`ffprobe`).
  - **line:** `fal-ai/whisper` hears the recorded line within 20% word error (the model kept
    our audio rather than dropping or replacing it).
  - **no text, identity:** the stylised-clip board's three-vendor panel questions over the
    still and the frames (majority).
  - **lips:** the same panel sees 4 frames per second, each labelled with its time and whether
    the line is being spoken then (from the line's measured speech spans), and judges whether
    the mouth moves with the speech (majority "synced").
- **Board metric:** `avatar_score`, the mean over judged clips of the panel's median
  performance rating / 5 for a passing clip and 0 for a failing one. It is a unit interval and
  higher is better; `pass_rate` (passed / judged clips) is published beside it, so a consumer
  can require at most one failure in 8.
- **Errors:** a clip that could not be judged is an error, not a fail. A row with more than one
  error is published with `excluded: true`, never ranked, and retried next run (3 runs in all).
- **Price:** each row's `billing.tasks` lists one line per task the host accepted: `{task_id, usd, seconds, wall_s, ok}`. `task_id` is the host's task id (fal's request id). A fal task has `usd: null`: the board's key may run models but not read bills, so a reader with a billing key prices the task by its id (fal's `/v1/models/billing-events`, the sum of `cost_total`). `billed_at` is when the tasks ran; renewal re-runs one clip when no task succeeded or that is old.
  Every row is `host: "fal"`: a talking avatar is a person, so it never runs on Kie (no DPA).
- **Identity:** `results.json` records the item-set digest, the prompt sha256 (direction, tail,
  judge prompt, schema, frame rate), the transcriber, word-error ceiling and panel. A change to
  any of them, or to `HARNESS_VERSION` (which includes the stylised-clip harness version whose
  fal, whisper and panel plumbing this board loads), starts a new board.

## Photoreal set (`items-photoreal.json`, `results-photoreal.json`)

A second version of the board for the other way a small business uses an avatar: the owner's
own face, from a webcam or phone, speaking in the owner's own (cloned) voice. The stylised stills
cannot tell which model is best at that: a model can refuse cartoons and be the best on people.

- **Clips** (4 per model): 2 synthetic photoreal stills, a phone-selfie baker and a webcam
  potter (`stills/`, FLUX1.1 [pro] ultra in raw mode; no real person) x 2 lines: `own_voice`,
  spoken by Kyutai Pocket TTS 4.0.1 in a designed voice (the engine that speaks an owner's
  clone), and the stock `exclaim` line.
- Same checks, metric and pass bar; with 4 clips a passer needs 4 of 4.
- Its own identity (`item_set_sha256`, `dataset_id` `evalrank-talking-avatar-photoreal`), so
  neither version ever restarts the other.
- **Rented-GPU rows.** A model with no fal endpoint can still be measured: run it on a
  serverless GPU (`gpu_spike/`), then `harness.py --items items-photoreal.json gpu-row` judges
  its clips with the same checks and stores a `gpu` price instead of a fal `billing` window:
  GPU $/s, measured GPU seconds per video second, cold start, and $ per 30 s reel warm and cold
  (cold adds the cold start and the idle seconds the container stays billed). A GPU row is not
  a fal endpoint, so it never becomes a pick on its own.

```sh
python3 harness.py --items items-photoreal.json run --results results-photoreal.json --models a/x,b/y
modal run gpu_spike/infinitetalk_modal.py::spike --clips /tmp/it
python3 harness.py --items items-photoreal.json gpu-row --results results-photoreal.json \
  --clips /tmp/it --endpoint modal/infinitetalk-480p-lightx2v --name "InfiniteTalk 480p (Modal H100)" \
  --gpu '{"provider": "modal", "gpu": "H100", "usd_per_gpu_second": 0.001097, "idle_s": 60, "price_source": "..."}'
```

## Check validation

`python3 harness.py calibrate --sample <jsonl>` runs the post-generation checks on labelled
local clips. On 2026-11-14 the sample was 33 clips from the first run, one panel-failed and one
panel-passed clip per model where it had both, labelled by eye from 2 fps contact sheets:

| Check | Agreed |
| --- | --- |
| no text | 33 of 33 (4 clips with burned pseudo-Chinese captions, all Kling) |
| identity | 33 of 33 (5 changed: added hair, an added scarf, a new top, a human face) |
| lips | 30 of 33 (2 frozen mouths) |

The three lips misses are clips the panel called frozen that the 2 fps sheets read as moving;
the panel sees 4 fps and named the mouth "keeping almost the same shape", so it errs strict, on
the side of never shipping a mouth that does not move. Rerun the calibration whenever the panel
or a prompt changes.

## Refresh

The clip and avatar workflows share a queue because they can use the same billing key and
endpoint. Each paid scoring or repricing batch starts at the next UTC minute. The usage API
reads the half-open window through the next minute after completion. Use a dedicated key
for a concurrent manual run to keep its bill separate.


`.github/workflows/talking-avatar-board.yml` runs by hand for now; its weekly run is paused until a model is scored only once. It scores at most two new or
retryable endpoints per item set. It then measures at most one due passing endpoint on each
of the stylised and photoreal sets. Board leaders renew eight days before their 28-day
billing windows expire. A quiet week costs $0.

Scoring exceptions and excluded rows share the three-attempt limit per endpoint and item set.
The board records exceptions in `failed_attempts` without replacing a measurement or refreshing
its date. The workflow saves completed scores and attempt counts before reporting failure.
Use `run --models <endpoint>` with the appropriate results file to retry an exhausted endpoint.


The manual workflow defaults to price renewal only. Use its optional `endpoint` input to
prioritize a serving endpoint when it differs from the board leader. Only eligible, due
endpoints can generate a paid probe. Select `full_board` to also score new candidates. The
workflow needs `FAL_API_KEY` (the board's own key) and `OPENROUTER_API_KEY`.

```sh
FAL_API_KEY=... OPENROUTER_API_KEY=... python3 harness.py run --results results.json
```

## Rights

The scores, lines and stills are EvalRank's own data, published under this repository's
Apache-2.0 license. Clips are not published.

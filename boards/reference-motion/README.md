# Reference-motion board

An open EvalRank board that ranks **reference-motion video models**: one photo plus one silent
guide clip becomes a new clip. The photo gives the looks (person, clothes, product, place). The
guide gives only the action, its timing and the camera path. A small business uses this to put its
own product or person into a movement filmed once.

No public leaderboard measures following a guide clip (checked 2026-12-31). The closest is
LMArena's video-edit ranking, where the model is also given a source video, so it helps set the order
in which models are tried here. This board then decides.

## Results of the first round

The round ended on 2027-01-01, after 16 models. **One model passed: Magi 2**, with 7 of 8 clips, score 0.725, at $0.10 per second of 1080p video
(normal list price, 2026-12-31). It failed the stirring brief: the picture jumps at 4.96 s.

**A clip counts only if the judges and a blind check by eye both pass it.** The judges alone are not good
enough yet. They gave the eye's verdict on 44 of 55 (80%) of this round's clips and on 72 of 87 (83%) of all clips
checked by eye. The planned bar was 90%, so **they missed it**, and this round is published on both
checks together. They passed no clip the eye called critical. Weekly runs stay off (see Check validation).

| Model | Result | Clips passed | Failed |
| --- | --- | --- | --- |
| Magi 2 | passed | 7 of 8 | stirring |
| MiniMax H3 | failed | 5 of 7 | candle, checklist |
| Wan 3.0 | failed | 4 of 6 | pouring, gift-box |
| PixVerse V7 | failed | 3 of 5 | pouring, plant-shop |
| HappyWan Prime | failed | 2 of 4 | sunglasses, gift-box |
| Muse Video 2 | failed | 2 of 4 | stirring, gift-box |
| Kling 4.0 | failed | 3 of 6 | pouring, introduction, candle |
| Seedance 2.6 | failed | 3 of 6 | pouring, sunglasses, introduction |
| HappyWan | failed | 1 of 4 | stirring, pouring, gift-box |
| Flux 3.1 Video | failed | 1 of 4 | stirring, pouring, gift-box |
| Gemini Omni 1.2 Flash | failed | 1 of 6 | stirring, pouring, plant-shop, gift-box, candle |
| Seedance 2.6 Flash | failed | 1 of 3 | stirring, pouring |
| HeyGen Video | failed | 0 of 2 | stirring, pouring |
| H3 Max | failed | 0 of 2 | pouring, gift-box |
| Wan 3.0 Prime | undecided, stopped | 0 of 1 | pouring |
| Kling 4.0 Flash | undecided, stopped | 0 of 1 | gift-box |

"Clips passed" counts the clips with a final verdict. A model stops at its second failed clip, so most
failed models have fewer than 8, and a clip whose retake was never made or judged is left out. Two of
Seedance 2.6's fails are refusals: it took our generated photos of people for real ones. We stopped
testing Wan 3.0 Prime after two clips. Pouring is a final fail; one judge and the check by eye failed gift-box, and its
retake was not made, so it stays undecided. Kling 4.0 Flash failed its only clip when the round ended, so it stays
undecided too. One clip per brief is a small sample: this board says which
models can do the job, not by how much one beats another.

## Method

- **Clips** (8 per model, `items.json`, every file sha256-pinned): 5 s at 720p or the next size up, 4 tall and 4 wide,
  one photo and one guide each, hardest first. Photos and guides are generated or drawn; they show
  no real person. Guides are 30 fps, silent, exactly 5 s.

  | Tall (9:16) | Wide (16:9) |
  | --- | --- |
  | stirring pasta | pouring juice from a jug |
  | putting on sunglasses | walking through a shop |
  | a spoken introduction with gestures | opening a gift box |
  | moving in on a candle | ticking a row on a screen |

  Stirring and pouring are first because they broke the models they were written against: food that
  melts, a jug that jumps into a hand.
- **Candidates:** found every run in fal's catalogue, with no hand list and whatever the endpoint is
  called: every active endpoint that makes a video and whose input schema takes a list of photos and a
  list of guide videos together, a usable resolution, 5 s, and both 9:16 and 16:9. A model no public
  ranking knows yet is a candidate like any other.
- **Order:** the rankings only set the order. Models in LMArena's `video_edit` ranking come first, then
  those only in its `image_to_video` ranking (both CC BY 4.0), each in rank order; then unranked models,
  newest fal listing first. A rank is joined to an endpoint only when brand, version and tier are all
  equal: "Seedance 2.6" is never "2.6 Flash".
- **Newest version only:** an older version of a line is not a candidate once a newer one takes the same
  inputs. That is a person's decision, never a rule that reads version numbers out of names. Each one is
  recorded in `set_aside.json` with the newer endpoint, its listing date and a link. The same file lists
  the fitting endpoints this round does not test (faster tiers, regions, variants tuned by the host), a
  tiers and variants taken back as candidates (HappyWan Prime, Wan 3.0 Prime, H3 Max, Seedance 2.6 Flash, Kling 4.0 Flash), and the open questions, such as whether HappyWan replaces Wan 3.0: not known, so both are candidates.
  `python3 harness.py candidates` prints the queue, and every other endpoint that takes some picture and
  some video with the reason it is left out.
- **Data terms:** only a model fal marks `ready` for its enterprise terms (`enterprise_status` in its public
  API) is bought, because this board ranks models a business can send its own photos to. Any other is listed
  with that reason and never bought, and counts as a candidate again once fal marks it ready. A row
  published before this rule stays: Magi 2 was still `pending` on 2027-01-01.
- **Two small adapters:** PixVerse V7 takes lists of named references, so the request calls them `@photo`
  and `@guide` instead of "every reference image" and "the reference video". Magi 2 has no resolution
  setting and always makes 1080p, so none is sent and its price is its only price. The judges see
  every clip's frames at the same size (400 pixels on the short side), so the extra pixels do not help it.
- **Resolution:** `720p` when the schema offers it, else the smallest `<n>p` (any case) with
  720 < n <= 1080, so "768P" counts and "2K" does not. The row's `resolution` says which was used.
- **Input:** `reference_inputs` shapes the request a product sends: the photo and the guide as
  references, sound and captions off where the schema has the switch, and a prompt that says what
  each reference is for before the direction.
- **Checks:** a clip passes only if all pass.
  - **delivered:** fal returned a video. A content-policy refusal, or a refusal of the valid photo
    or guide, fails the clip and its code is published. Any other failure is an error.
  - **format:** the asked shape within 3%, 4.75 to 5.5 s, and no audio track after the delivery
    step, which drops it. A model that always adds sound is not failed for it.
  - **no_cut:** no sudden picture change that the guide lacks. Every frame is compared with the next
    on a 64-block-long picture. A block counts when it changes by at least 20 of 255 and at least 3
    times as much as in any of the 4 frames on each side; 8% of the blocks make a jump. So a jug
    that is on the table in one frame and in a hand in the next is caught, and a pan or a fast hand
    is not.
  - **action, subject, intact:** a three-maker vision panel sees the photo, 10 frames of the guide
    and 8 frames a second of the clip, each labelled with its time. `action`: the direction is
    followed with the guide's timing and camera. `subject`: the photo's people, products and place,
    each the right number of times. `intact`: nothing melts, appears, vanishes, swaps or jumps, and
    nothing of the guide's scene shows. **Any one judge that fails a check
    fails the clip.** While any judge's answer is missing, the clip is an error, never a pass. A clip
    that fails `format` or `no_cut` fails whatever the judges say. Each clip's row has every judge's
    answer in `judge_answers`.
- **Retake:** a clip that exactly one judge fails, with every judge's answer present and `format` and
    `no_cut` passed, is made once more from the same inputs. **The second clip's verdict is final**, under
    the same rule. A clip two or three judges fail, or that fails `format` or `no_cut`, gets no retake.
    The row keeps both clips' answers (`first_take` holds the first one's) and both task lines in
    `billing`. The published price is that of a single clip.
- **Board metric:** `motion_score`, the mean over judged clips of the panel's median quality / 5 for
  a pass and 0 for a fail. `pass_rate` (passed / judged) is beside it; the bar is 7 of 8.
- **Status:** `passed` with 7 passed clips of 8, `failed` at the second failed clip, otherwise
  `undecided`: a model that is not finished is never called passed or failed.
- **Errors:** a clip that could not be made or judged is an error, not a fail. An undecided row is
  `excluded`, never ranked, and tried again (3 runs in all). The clips it already has are kept.
- **Provider outages:** when fal's final answer is that the provider behind it was down, that request is
  over and not billed. A run sends at most 2 new requests for a clip. Then the clip is `not_made` and
  the model is undecided: it gets no row, and a later run makes only what is missing. A refusal or a
  bad format is the model's own result and is never sent again.
- **Play order:** the two hardest clips go first, one at a time. Then two at a time, or one at a time
  after a fail, so no clip is paid for once the result is known. A weak model costs two clips.
- **Stop rules:** a model stops at its second failed clip, because 7 of 8 is then out of reach. Its
  row has `stopped: true`, is `excluded`, and is final. Once a model passes, lower-ranked models of
  its maker are skipped; if it fails, they stay. Once two makers pass, only makers on the US and EU
  list (`US_EU_MAKERS`) are still tried, until one of them passes; if one already has, the round is
  over. Only passers ranked ahead of a model count, so a better-ranked newcomer is always tried.
- **Published price:** a row's `usd_per_second`, the normal list price of this board's request without
  limited-time offers. A person reads it from the model's page into `normal_prices.json`, with the link,
  the date and any offer named there. It is `null` until recorded, and a model that passes cannot be
  published without it. A bill or `list_price` may hold a discount, so neither is the published price;
  a bill above the normal price means the recorded one is out of date.
- **Bills:** `billing.tasks` has one line per task fal accepted, `{task_id, usd, seconds, wall_s, ok}`,
  with `usd: null`: a reader with a billing key prices the task by its id. The guide is as long as
  the clip, so the bill per output second is the dearest case. A passer's price is measured again
  with one clip when its last bill is 20 days old.
- **Identity:** a change to the items, the prompts, the judge schema, a frame or jump setting, the
  panel, `HARNESS_VERSION` or the stylised-clip harness version starts a new board. Clips already paid
  for are kept and judged again. Each is stored under a fingerprint of what it was made from (the
  request wording, direction, shape, photo, guide, length), so only a changed item is made again.
- **The candle's ending:** the direction asks for a candle at least half as wide as the picture in the
  last frame. It used to say "fills most of the picture", which judges read in two ways. The new
  wording was written after seeing two clips that end at 58% and 52%, so those two prove nothing.

## Money

`--max-usd` is required. Every job is counted before it is sent, at a deliberately high estimate
(`reserve_usd`), because the board's key cannot read fal's bills. Only a job that cannot have been
billed is taken off again: one fal never accepted, or one fal itself reports as failed. Panel calls
are counted at their real cost.

`state.json`, beside the results, is written before and after every paid step. A killed run started
again counts what it had spent, reads back finished clips, and polls jobs fal had accepted. A job that
was sent with no answer is **never sent again on its own**; its clip is an error (`unknown_job`) until
someone runs with `--resend-unknown`. The workflow commits the file even when a step fails. Losing the
file loses this protection.

## Check validation

`python3 harness.py calibrate --sample <jsonl> --answers <jsonl> --max-usd 15` runs the checks on
local clips judged by eye. `--answers` keeps every panel answer, so a killed run pays for none twice,
and the limit counts all tries in the file. A `run` can read the same file. It prints agreement per check, the misses and the false
alarms. It exits 0 only if the panel passes the bar: no clip judged critical gets through, and at least
90% of all clips get the eye's verdict.

**The panel has not passed the bar on clips it was not adjusted on.** It began with three tries on 2026-12-31, on 28 clips judged by eye (19 good, 9
broken, 8 of those critical), $14.05 in all. Every judge answered every time.

| Try | Change | Right | Critical clips let through | Other misses | False alarms |
| --- | --- | --- | --- | --- | --- |
| 1 | the prompt and frames in this harness | 26 of 28 | 2 | 0 | 0 |
| 2 | two more written questions, on people and on moving things | 23 of 28 | 3 | 0 | 2 |
| 3 | try 1's prompt, frames 512 pixels on the short side, not 400 | 21 of 27 | 2 | 1 | 3 |

Try 3 stopped at the spending limit with one clip left, which could not have changed the result. The
harness keeps try 1's settings. What gets through is small and short: pieces of food that fuse for a
few frames while they are stirred, and a person's forearms that become someone else's. One judge often
saw the fault and the other two outvoted it. The same clip can get another verdict in another try, so
a difference of one or two clips between tries means little.

These tries used a majority vote. Two blind tests followed. Each had 16 new clips, 8 from each of two
models, judged by eye before any judge saw them, and a rule fixed before the clips were made. The bar was
15 of 16 and no critical clip let through. **Both missed it:**

| Blind test | Rule | Right | Critical clips let through | Other misses | False alarms |
| --- | --- | --- | --- | --- | --- |
| 1 | strict: any one judge fails a clip; the candle's old wording | 13 of 16 | 0 | 0 | 3 |
| 2 | second look: a fault only one judge reports counts only if another judge agrees; the candle's new wording | 14 of 16 | 1 | 1 | 0 |

The second look is removed. The harness uses the strict rule with the candle's new wording, and since version 5 the retake. Counted again
from the stored answers, at no cost:

| Clips | Strict rule, right | Critical clips let through |
| --- | --- | --- |
| 28 older clips | 27 of 28 | 0 |
| blind test 1 | 15 of 16 | 0 |
| blind test 2 | 15 of 16 | 0 |

**These counts are hindsight, not a passed test.** The strict rule was written before both tests, but it
was chosen again after seeing their answers, and the candle's wording was changed after test 1. False
alarms are thinly tested: only 16 of the 32 blind clips were good, and the rule fails 1 of them. One
broken clip got past all three judges (a watch that vanishes from a wrist), which no voting rule can
catch.

So the first round is the next blind test. Each of its clips is judged by eye first, and the round stops
if the panel passes a clip the eye calls critical or disagrees on more than 1 in 10 clips.

**The first round stopped on that rule after 17 clips** (2026-12-31): the panel agreed with the eye on 13.
It passed no critical clip. It failed three clips the eye passed, each on one judge's word, and passed one
the eye failed. All four are the stirring brief.

At that point, counted over every clip checked by eye, the 17 and the 32 of the two blind tests recounted
under the strict rule, they agreed on 41 of 49.

**The owner then chose to go on, with one more condition for this round only** (2026-12-31, set after those
results and before any further clip):

- A clip counts as passed only when the panel passes it **and** the check by eye passes it. This holds for
  every clip of every model, the ones already judged included.
- The eye verdict is written down before the panel judges, in `eye_verdicts.json`, by the clip's sha256.
  A row's clip has both, `panel_passed` and `eye_passed`, and `passed` only when both are true. Neither
  is ever changed to match the other. A clip nobody has checked by eye is undecided.
- A clip the panel passes and the eye fails gets no retake. The retake stays for one judge's fail.
- The 1 in 10 bar no longer blocks publishing this round. Instead `results.json` carries the real
  agreement, `eye_agreement`, counted from that file. So the results rest on a person's check as much as on
  the panel, and the weekly run stays off until the judges pass a fresh blind check alone.

**By 2027-01-01 the judges agreed with the eye on 44 of 55 (80%) of the round's clips and on 72 of 87 (83%) of
all clips checked.** The bar of 90% is missed on both counts. **No critical clip ever passed.** Of the 15
disagreements, 10 are clips the panel failed and the eye passed. One of those was the eye's own miss: the jump at
the end of Magi 2's stirring clip, which the jump measure found. The eye's verdict is kept as it was written, so it
counts as a disagreement, and the clip stays failed.

| Brief | Agree |
|---|---|
| stirring | 10 of 18 |
| candle | 5 of 7 |
| gift-box | 14 of 16 |
| introduction | 5 of 6 |
| sunglasses | 6 of 8 |
| checklist | 10 of 10 |
| plant-shop | 6 of 6 |
| pouring | 16 of 16 |

**The retake rule was added after seeing results** (2026-12-31, 8 clips into the first round). Two models
had been put out by a clip that one judge alone failed and the eye had passed. Up to then the strict rule
had failed 2 of the 19 clips the eye called good. At that rate a model with no real fault would fail two
of its eight clips, and be out, about 1 time in 5. A second clip lets chance faults and one judge's
mistakes go, and still fails a model that repeats a fault. It also gives a model with a real fault only
one judge saw a second chance, so a pass now means a little less. **No blind test has measured this rule.**
The tests before it missed the bar or are hindsight.

The rule applies to every model alike. A retake that could no longer change a model's result was not made.

`no_cut` alone was measured on 2026-12-31 on 28 clips judged by eye (19 good, 9 broken, one of them by
a jump):

| | Result |
| --- | --- |
| The jug that jumps into a hand between two frames | found, 15.3% of the blocks at 0.67 s |
| False alarms on the other 27 clips | 0 (largest step 5.7%; on a good clip 4.3%) |
| 18 frames cut out of a good clip, where at least 8% of the picture then differs | 38 of 42 found |
| Hard cut from one clip to another | 56 of 57 found |

The settings were chosen on these same clips, so the first rounds are their real test. It does not
see things that melt, double or fade: those are the panel's.

## Run

`make` makes clips and judges none, all 8 per model, so they can be labelled first (`--cases` makes only some). Its spend stays in
the open round: a later `run` with the same `--results` and `--keep-clips` counts it, judges those
clips and does not pay for them again.

Needs Python 3.12, `ffmpeg`, `FAL_API_KEY` and `OPENROUTER_API_KEY`.

```sh
python3 harness.py candidates
python3 harness.py run --results results.json --max-usd 80
python3 harness.py run --results results.json --max-usd 45 --models alibaba/wan-3.0/reference-to-video
python3 harness.py make --results results.json --max-usd 25 --keep-clips clips --models minimax/h3/reference-to-video
python3 harness.py reprice --results results.json --max-usd 11
```

The weekly workflow (`.github/workflows/reference-motion-board.yml`) scores at most one new model and
renews old prices. Its schedule is off until the judges pass a fresh blind check without the eye.

# Quick-decision board

An open EvalRank board for one question: **which model makes short, typed choices best, cheapest and
fastest?** The model gets a short text and a closed list of options, and picks one. It feeds the
`quick-decision` cell (`catalog/manifest.json`, family `evalrank-quick-decision`).

Public decision boards score mostly decision-only models and few general ones (checked 2026-12-27),
so EvalRank runs this board itself and publishes every row.

## The ten kinds

| Kind | What is decided | Options | Items |
| --- | --- | --- | --- |
| `mail_kind` | what kind of mail this is | 6 | 38 |
| `mail_ask` | what the sender wants now | 6 | 39 |
| `draft_reply` | send the draft, use my words, do not send | 4 | 40 |
| `lasting_rule` | a rule to keep, or for this case only | 4 | 30 |
| `same_question` | do two questions mean the same | 3 | 37 |
| `wants_person` | does the writer want a human | 3 | 35 |
| `fact_in_text` | does the text support a statement | 3 | 40 |
| `only_thanks` | is there anything left to do | 4 | 36 |
| `pick_one` | which listed tool or record is meant | 6 | 40 |
| `may_act` | does the instruction allow this act | 3 | 38 |

`kinds.json` holds the instructions and what each option means; `items.jsonl` holds the 373 items with
their keys. 150 items (40%) are not in English, over 16 languages. Every kind has one option for "the
text does not settle it": 92 items have that answer. Guessing scores about 0.26.

## Method

- **Call:** one per item, no examples, the prompt in `harness.py`. Temperature 0, unless the model does
  not take it (`differs` then says `temperature_not_sent`). The host's JSON schema holds the answer to
  the options where it can (`output`: `schema`), else a plain JSON object (`json`).
- **Option order:** the same for every item of a kind, with "the text does not settle it" last. It is
  not balanced, and it moves some models: see "Option order" below.
- **Reasoning:** always set outright, at the least the model allows. `mode` says which: `reasoning_off`,
  `reasoning_low` and so on. **Whoever uses a row should send that mode too.** `medium`, for the ten best
  rows and `anthropic/claude-haiku-5.5` as the spend limit allows, is the same test at medium effort: a
  fact beside the score, never the score.
- **Score:** balanced accuracy inside each kind (the share right for each correct option, averaged over
  the options), then the plain average over the kinds.
- **Errors are wrong answers.** They stay in the total and `errors_by_type` shows them: `wrong_shape`,
  `not_an_option`, `empty`, `cut_off` (8,256 tokens), `refused`, `timeout` (60 seconds), `no_reply`.
  Nothing is repaired: JSON inside a code fence is `wrong_shape`. **No row is left out for its errors.**
  `errors_by_host` says which host they came from and how many items it answered: one bad host can fail
  for a model that does well elsewhere. Timeouts and missing replies name no host (`unknown`).
- **The host's faults** (429, 5xx, a lost connection) are tried five times, then once more at the end.
  With more than 1% of the items still open the row is `unfinished`; a model no host serves to this key
  is `unavailable`. Neither has a score, and both are tried again every run.
- **Candidates:** every OpenRouter text model with structured output or a response format, at most $2/M
  input and $10/M output tokens, released in the last 365 days, no `:free`, `:batch` or `~` alias.
- **Decision-only models** answer on another endpoint, so a chat model cannot be swapped for one. They
  get the same items and stand apart in `decision_models`, `servable: false`, never ranked.
  `openai/gpt-6-luna-decisions` and `openai/gpt-6-luna` are two products.

## Reading a row

- `range_95` is the score's 95% range, from the number of items. It treats the items as a draw from a
  larger pool of such items. **Two rows whose ranges overlap may well be equal.** To compare two rows, use
  the gaps under "How big a real difference is".
- `wrongly_sure_rate`: of the items the text leaves open, how often the model picked a definite answer.
  `wrongly_unsure_rate`: of the others, how often it said the text leaves it open. Read them together: a
  model that always declines has a perfect first number and a bad score.
- `seconds_p50` and `seconds_p90` are whole calls, as seen from the machine that ran the board, 8 at once
  per model. They compare rows and promise nothing about your network.
- `cost_per_1000_usd` is what was billed for 1,000 decisions in the row's mode. A missing or zero price
  is null ("no price"), never free. Timeouts have no known bill and are left out of it.
- Quality, speed and cost are never blended into one number.

## The first full run (2026-12-27)

169 models met the candidate rule and were tried to the end; 163 have a score. `results.json` holds every
row, refreshed weekly, so the figures below age.

| Rank | Model | Mode | Score | Not English | Median s | $ per 1,000 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `openai/gpt-6.1-sol-pro` | low | 0.997 | 0.993 | 3.48 | 3.52 |
| 1 | `openai/gpt-6.2-sol` | low | 0.997 | 1.000 | 0.79 | 0.726 |
| 3 | `openai/gpt-6.2-sol-pro` | low | 0.993 | 0.988 | 2.28 | 3.73 |
| 4 | `openai/gpt-6.1-terra-pro` | low | 0.991 | 0.992 | 2.93 | 1.88 |
| 5 | `google/gemini-4-hydrogen` | low | 0.989 | 0.985 | 2.08 | 1.99 |
| 6 | `openai/gpt-6.1-sol` | low | 0.989 | 0.993 | 1.41 | 0.781 |
| 7 | `anthropic/claude-sonnet-5.6` | low | 0.985 | 0.985 | 1.40 | 1.61 |
| 8 | `google/gemini-helium` | minimal | 0.985 | 0.989 | 1.14 | 0.863 |
| 9 | `google/gemini-3.8-flash` | low | 0.982 | 0.980 | 2.29 | 0.555 |
| 11 | `openai/gpt-6.1-terra` | off | 0.976 | 0.969 | 0.90 | 0.353 |
| 14 | `meta/muse-ember-1.1` | minimal | 0.960 | 0.970 | 0.78 | 0.053 |
| 25 | `mistralai/mistral-5-flash` | low | 0.937 | 0.912 | 0.99 | 0.057 |
| 32 | `mistralai/mistral-5-nano` | low | 0.922 | 0.918 | 0.87 | 0.033 |
| 54 | `openai/gpt-6-luna` | off | 0.875 | 0.892 | 0.56 | 0.035 |
| 60 | `tencent/hy4.1-flash` | off | 0.862 | 0.876 | 1.55 | 0.018 |
| 100 | `anthropic/claude-haiku-5.5` | off | 0.766 | 0.743 | 0.91 | 0.064 |

Rows after the ninth are picked to show the cheap end; the ranks are those of the whole board.

- **The first eight cannot be told apart, and the test is too easy for them.** The two best miss one item
  of 373, the eighth misses five. Which of them is first is mostly chance; compare their price and speed.
- **Reasoning matters for some.** At medium effort `anthropic/claude-haiku-5.5` scores 0.887 for $0.101 per
  1,000. `google/gemini-helium` gains 0.012 (range 0.003 to 0.024) at about 2.7 times its price. The other five
  tried (`claude-sonnet-5.6`, `gpt-6.2-sol`, `gemini-3.8-flash`, `gemini-3.7-flash`, `gpt-6.1-sol`) show no
  gain. Four of the ten best have no medium figure yet: the run's spend limit came first.
- **One candidate has no row:** `x-ai/grok-4.20-multi-agent` was stopped after 87 items by the spend limit,
  at about $12.70 per 1,000.
- **No score:** four models are `unavailable`; two are `unfinished` because their host kept answering 429.
- **Errors:** 57 unreadable or missing answers in the 163 scored rows, in 15 of them. The most is 16, for
  `qwen/qwen3.5-27b`, and all 16 came from one host, Alibaba, which put the answer in a list in 16 of its
  17 replies. The model's other hosts had no error in 356. Its `:tee` twin scores 0.722 against 0.685.
- **Decision-only models:** 36 of 39 have a score. The best is `google/gemini-decision-2`: 0.957 in 0.32 s
  for $0.028 per 1,000.

### How big a real difference is

A paired bootstrap: 20,000 times, items are drawn again inside each kind and correct option, the same draw
for every model, and the gap between two models is measured. (Each group draws one item fewer than it has,
so that small groups do not look too certain.) Over all pairs of scored rows:

| Gap between two rows | Pairs whose 95% range leaves out zero |
| --- | --- |
| under 0.020 | 1% |
| 0.020 to 0.025 | 6% |
| 0.025 to 0.030 | 16% |
| 0.030 to 0.035 | 33% |
| 0.035 to 0.040 | 52% |
| 0.040 to 0.045 | 72% |
| 0.045 to 0.050 | 93% |
| 0.050 to 0.055 | 99% |
| 0.055 and more | all |

This covers only which items were drawn. The order of the options adds to it (next part), so:

**Rule of thumb:** a gap under 0.035 is usually no difference. A gap over 0.05 usually is one between two
rows that both score 0.9 or more; lower down, wait for 0.08. Near the top the ranges are narrower: about
0.02 either way between two rows that both score 0.93 or more. No correction is made for comparing many pairs
at once, so a single surprising pair can still be chance.

### Option order

Nine models answered every item again with the options in reverse order, six of them also in the same order.
One run each:

| Model | Board | Same order again | Reversed |
| --- | --- | --- | --- |
| `openai/gpt-6.2-sol` | 0.997 | not run | 0.991 |
| `meta/muse-ember-1.1` | 0.960 | 0.964 | 0.956 |
| `mistralai/mistral-5-nano` | 0.922 | 0.917 | 0.924 |
| `openai/gpt-6-luna` | 0.875 | 0.861 | 0.849 |
| `google/gemma-4-31b-it` | 0.836 | not run | 0.845 |
| `deepseek/deepseek-v4.1-flash-1214` | 0.826 | 0.832 | 0.846 |
| `anthropic/claude-haiku-5.5` | 0.766 | 0.763 | **0.803** |
| `qwen/qwen4-35b-a3b` | 0.739 | 0.741 | 0.749 |
| `mistralai/mistral-small-2603` | 0.547 | not run | 0.536 |

`claude-haiku-5.5` gains 0.037 from the other order, more than most gaps between neighbours; `gpt-6-luna`
loses 0.026. The three that score above 0.9 move by 0.006 or less. **Read a weak model's score as good to about
0.04 for this reason alone.** A next item set should give each item its own fixed order.

### Against the public boards

Rank correlation with this board over shared models, joined by name: DecideBench pair accuracy 0.95 (15
models), Pydantic schema decisions 0.70 and email triage 0.70 (38 each), Artificial Analysis EvalSafe-O*NET
0.75 and When2Call 0.64 (24 each), Atlan 0.67 (33). **Most of these shared models are decision-only.**
At most 7 general models are shared with any one of them, too few to say anything: on Atlan those 7 lie
between 0.92 and 0.94, and their order does not match ours (-0.32).

## Who wrote and labelled the items

**No person has read the labels.** A Claude model invented every text and set every key, and two blind AI
readers checked each draft before the first set was locked. Which model did that first blind reading was not
recorded for nine of the ten kinds; it may be the same family as the writer, so its near-perfect agreement
proves little.

Two strong models from other makers, `openai/gpt-6.3-astra` and `google/gemini-4-neon`, then labelled the
items blind. Both are above the board's price limit, so neither is a candidate. `outside_labels.json` has
the figures per kind:

| Of 554 labelled items | |
| --- | --- |
| first outside model gave the key | 531 (95.8%) |
| second outside model gave the key | 542 (97.8%) |
| the two agreed with each other | 536 (96.8%) |
| neither gave the key | 9 |

For `fact_in_text` these are all 75 drafts, because the same two models chose which drafts to keep.

- **Those 9 were removed, never changed.** In each, a careful reader could dispute the key.
- **7 more were removed after the pilot.** Items that at least four of six pilot models missed were read
  again, 29 in all. 22 stayed because the key follows from the option meanings. The 7 have their reasons
  in `outside_labels.json`.
- **13 "the text does not settle it" items were added**, because few of them were left. They come from 30
  drafts. For each of the 13, both outside models and a third, `meta/muse-wonder`, gave the key blind.

- **17 more were removed after the first full run**, when a review found that the rule above had been applied
  unevenly. No key and no text was changed, and every row was scored again from the answers it had already
  given.
  - 8 were the items that one of the two outside models had answered differently.
  - 6 were `lasting_rule` items with a remark about the thing just shown ("No emojis." after one caption).
    "This case only" is a fair reading, the reason six like them had left earlier. Two of the 6 are also
    among the 8.
  - 2 have another fair reading, seen when the items the best models missed were read again.
  - 2 had a sender with the name of a known real person, and 1 had a sentence that is not correct Arabic.
- **23 kept items carry a remark from an outside model** (`kept_with_a_note`). All were read. Most remarks only say
  why the answer is open; both models still gave the key on every one of the 373 items.

**This can favour some makers.** Claude wrote the items; models from OpenAI and Google had a say in which
ones left. **The order at the top depends on it:**

| Item set | First four |
| --- | --- |
| 390 items, as first run | `claude-sonnet-5.6` 0.982, `gpt-6.2-sol-pro` 0.980, `gemini-4-hydrogen` 0.978, `gpt-6.2-sol` 0.977 |
| without the 6 `lasting_rule` items | `gpt-6.1-sol-pro` 0.987, `gpt-6.2-sol` 0.987, `gpt-6.2-sol-pro` 0.986, `claude-sonnet-5.6` 0.982 |
| 373 items, this board | `gpt-6.1-sol-pro` 0.997, `gpt-6.2-sol` 0.997, `gpt-6.2-sol-pro` 0.993, `gpt-6.1-terra-pro` 0.991 |

In the pilot, putting the first 9 removed items back took 0.014 from the Gemini model, 0.012 from the larger GPT
model and 0.002 from the Claude model, on the set of that day.

So do not read a maker's lead at the top as a finding. The same eleven models fill the first eleven places
in all three.

**The items the best models still miss:** `wants_person-024` is missed by seven of the ten best and
`only_thanks-024` by five. Both outside models gave the key, and it follows from the option meanings.

## What the set can and cannot show

- **It was tuned while looking at six models:** `deepseek/deepseek-v4.1-flash-1214`,
  `qwen/qwen4-35b-a3b`, `openai/gpt-6-luna`, `anthropic/claude-haiku-5.5`, `google/gemini-3.8-flash` and
  `openai/gpt-6.2-sol`.
- **Easy items were dropped.** The best pilot model scored 0.980, over the 0.97 limit set beforehand. So 14
  items per kind left, only from those all six had right, by a rule fixed before the pilot. Scores here are
  therefore lower than on everyday text. This costs the six themselves a little: nine other models had only 91
  to 99% of the dropped items right, so a pilot model may stand up to about 0.01 too low against the rest.
- **The best models are at the top of the scale** (0.997). The board separates cheap models well and strong ones
  hardly at all. It needs harder items before it can say which strong model is best.
- **`lasting_rule` has only two items with the answer "it could fairly be for this case or for all".** Each
  weighs 0.0125 of the whole score, four times a usual item or more, and both are a yes to an either-or
  question. The ten best have both right; among weaker models they add noise. More of them come with the next
  item set.
- **Harder items were preferred earlier too**, by the misses of four older models that are too old to be
  candidates: `openai/gpt-4o-mini`, `google/gemini-2.5-flash-lite`,
  `mistralai/mistral-small-3.2-24b-instruct` and `meta-llama/llama-3.3-70b-instruct`.
- **Kinds are small.** One kind alone is good to about 0.08 to 0.15; compare models on the whole score.
- The items and keys are public, so a later model may have read them. A changed item, option meaning,
  prompt or harness starts a new board (`results.json` carries the digests), and old and new scores are
  never mixed.

## Public boards to read beside this one

None of them counts here: they share too few general models with this board.

- [Pydantic: schema decisions and email triage](https://pydantic.dev/models/benchmarks/schema_decisions/) (CC BY 4.0)
- [DecideBench v2](https://huggingface.co/spaces/choyiny/decidebench-leaderboard) (MIT, items CC BY 4.0)
- [Atlan Decision Bench](https://decisionbench.ai/) (MIT)
- [Artificial Analysis Decision Index](https://artificialanalysis.ai/evaluations/artificial-analysis-decision-index),
  its When2Call and EvalSafe-O*NET parts

## Refresh

`.github/workflows/quick-decision-board.yml` runs by hand for now; its weekly run is paused until a model is scored only once. A run commits `results.json`. It needs the
repository secret `OPENROUTER_API_KEY` and fails without it. A scored row is not measured again, so its
speed and cost are as of `scored_at`.

```sh
python3 harness.py run --results results.json                                   # plan and price, asks nothing
OPENROUTER_API_KEY=... python3 harness.py run --results results.json --max-usd 15
```

Every reply is kept in `--trace` (default `.cache/`, not for the repository), so a stopped run goes on
where it was and pays for nothing twice. To measure a model afresh, use `--rescore` with a new trace.

## Rights

Items, option meanings, keys and scores are EvalRank's own, under this repository's Apache-2.0 license.
Every text is invented: no real mail, and no person or company meant. A name that matches a real one does so by
chance.

# Sound-generation board

An open EvalRank board that ranks **text-to-sound-effect models**: a short prompt goes in, and a
sound effect comes out that a small business drops into a reel, an app or an explainer (a click, a
whoosh, a door, rain). It is the only family of the `sound-generation` cell (`catalog/manifest.json`,
family `evalrank-sound-generation`).

No public leaderboard ranks fal's sound-effect pool (checked 2026-12-07). Arenas and papers cover
music or speech, or open models scored on AudioCaps-style captions, not the commercial endpoints a
product can call today. So EvalRank runs this board itself and publishes every row.

## Method

- **Prompts** (40 per model): EvalRank's own, CC0-1.0, in `items.json`. 8 each of **ui** (clicks,
  pops, chimes), **transition** (whooshes, risers), **impact** (hits, slams), **foley** (footsteps,
  pours, paper) and **ambience** (5-10 s beds: rain, café, beach). Each has a target length;
  97.2 s in all.
- **Candidates:** discovered every run, with no hand list: every active fal `text-to-audio`
  endpoint whose `license_type` is `commercial`, that is not a music, song or speech model, takes
  a text prompt and a length input reaching down to 1 s and up to 10 s. Stable Audio Open
  (`fal-ai/stable-audio`) is out whatever fal labels it: its community licence caps a user's
  revenue. `python3 harness.py candidates` prints the pool.
- **Input:** shaped from the endpoint's own fal input schema the way a product sends it
  (`sound_inputs`): the prompt, the target length clamped into the schema's range (rounded up
  where it takes whole seconds; a mixer trims a long take, it cannot grow a short one), one
  sample, no loop, wav or PCM out where offered, the safety checker on where offered.
- **A sound passes** when all five checks hold:
  1. **delivered:** fal returned an audio file;
  2. **audible:** ffmpeg decodes it, RMS at least -60 dBFS, peak at least -50 dBFS, under 0.1%
     of samples clipped;
  3. **length:** the audible span (leading and trailing silence under -50 dBFS trimmed) is within
     ±25% of the target; a one-shot (target 1.5 s or less) passes anything up to
     max(1.25 x target, target + 0.25 s), since a 0.3 s click for a 0.5 s ask is right;
  4. **match:** at least 2 of the 3 audio judges pick the prompt it was made from (below);
  5. **quality:** Audiobox Aesthetics production quality (PQ) at least **4.5**, for clips with
     at least 1 s audible (PQ scores 10 s windows and is noise on shorter ones).
- **Board metric:** `sound_pass_rate`, passed over judged sounds. A refusal or a failed generation
  fails; a transport or judge error is an error, and a row with more than 2 errors is
  **excluded** (retried next run, at most 3 times). A product treats 0.8 (32 of 40) as the bar
  for its fallback generator.
- **Price:** fal's list price at scoring time (`list_price`), plus `billing.tasks`: one line per
  task fal accepted, `{task_id, usd, seconds, wall_s, ok}`, where `usd` is that task's own bill
  (fal's `/v1/models/billing-events` by request id, the sum of `cost_total`, read with the key
  that ran it; `null` while unbilled) and `seconds` the length asked for. The board never states a
  price of its own.

## Panel

Each judge hears the clip (the audible span, loudness-normalised to -23 LUFS, 16 kHz mono wav)
and picks which of four descriptions it was made from, or **E, none of these**. The other three
are prompts from other categories, chosen and ordered by hash so every judge and every run hears
the same question. A judge first writes what it heard, so its pick is grounded.

Forced choice replaced a yes/no question because audio LLMs are yes-sayers: asked "is this a
glass shattering?", the first-planned panel said yes to 6 of 7 wrong clips. Picking from four
makes a yes cost something.

The panel was chosen by measurement (2026-12-07) on a pilot's 40 clips plus white noise, with 12
OpenRouter audio models tried:

| panel | right pick, true prompt shown | said "none" with it left out |
| --- | --- | --- |
| `qwen/qwen3.8-omni-flash`, `google/gemini-4-carbon`, `xiaomi/mimo-v2.6-pro` (used) | 36 / 40 | 36 / 41 (12% false yes) |
| `google/gemini-3.8-flash`, `openai/gpt-audio-mini`, `qwen/qwen3.8-omni-flash` (first planned) | - | 10 / 41 (76% false yes) |

Gemini 3.8 Flash misheard often (glass as a thud, a ding as a cat); GPT Audio Mini refuses
non-speech audio and takes no structured output. Every run re-checks the panel: **16 decoys**
(a scored clip asked with its own prompt left out and the other three drawn from the opposite
kind, sustained sounds for a one-shot and the reverse, plus a white-noise control) and refuses to
write the board if the panel says yes to more than **30%** of them (`decoys` in `results.json`).

## Running

```sh
FAL_API_KEY=... OPENROUTER_API_KEY=... python3 harness.py run --results results.json --budget-usd 5
python3 harness.py candidates
python3 -m unittest tests.test_sound_generation_board   # from the repo root
```

Needs ffmpeg, and for the quality check `audiobox_aesthetics` (CPU torch is enough). `--budget-usd`
scores the cheapest unscored candidates first and leaves the rest for a later run; the weekly
workflow (`.github/workflows/sound-generation-board.yml`) scores only new endpoints within $5 and
never restarts the board, so a quiet week costs nothing.

## Licences

- Prompts: EvalRank, CC0-1.0.
- Audiobox Aesthetics: Meta, CC-BY-4.0 (model weights and code), used unmodified to score PQ.
- Generated sounds are not published; only their scores are.
- No commercially licensed sound library is used anywhere on this board, as a prompt, reference or
  decoy: library licences that forbid AI development rule them out.

# Failure-lines boards

Two EvalRank boards that score **models and downloadable files** on one job: given the log of a
failed check, name up to three lines that show why it failed. They are the only families of the
`failure-lines` use case: `failure-lines-useful` (higher is better) and
`failure-lines-misleading` (lower is better). Both read `results.json` and are never blended.
They are **listed, not ranked**: a score here never changes a model's overall rank.

We found no outside benchmark that covers this job, so EvalRank runs one.

## Method

- **Cases** (145, private): logs of recently failed checks from 145 public repositories, one per
  repository, in 15 programming languages. None is from our own code. The logs, the repositories
  and the answers are not published. `case_set_sha256` names the set.
- **Request:** the log's lines with an id each, and one fixed instruction. The model answers
  `{"ids": [...]}` with up to three ids, or an empty list. Temperature 0, at most 128 output tokens.
  Hosted models are reached through OpenRouter, only at hosts that do not train on the text. The
  prompt, answer format and scoring were frozen before any log was collected
  (`protocol_sha256`, `system_prompt_sha256`).
- **Useful:** at least one named line shows the real cause, and no named line misleads. Where the
  log does not show the cause, an empty answer is useful.
- **Misleading:** at least one named line neither shows the cause nor belongs to the failure.
  Totals, exit codes and repeats of the message are harmless and count for neither.
- **Invalid:** an answer that is not the asked shape, names an unknown line or takes over a minute
  on a hosted model. It is not useful, and it stays in the total.

## Labels came from AI readers

No person has read the labels. Three AI readers labelled every log apart, before any model was
scored: two were Claude Opus 5.6 and one was Claude Sonnet 5.6. Another Claude Opus 5.6 pass then
read every case and settled the labels, and the file was locked. **Claude models may agree with
labels made by Claude**, so compare them with other models with care.

## What was dropped

332 logs were collected. Before any label, 133 were dropped: 83 were not an eligible check, 29
were too short, 15 were duplicates and 6 held sensitive text. 160 of the rest were labelled. The
readers dropped 4 that were not a test, build, lint, type or format check, and 11 were a second log
from the same repository. In 26 logs our trimming had cut error lines. We put them back and
labelled those logs again before locking.

## What the set can and cannot show

- **Mix:** 89 tests, 37 builds, 14 lint, 3 format and 2 type checks. That is mostly tests and
  builds, so there is no separate score for format or type checks.
- **Hidden causes:** in 38 of the 145 logs the cause is not in the excerpt, so an empty answer is
  right. `useful_with_cause` is the score on the other 107 alone.
- **A floor to compare with:** always answering nothing scores 32% useful (47 of 145: those 38,
  and 9 more where only weak lines are left) and 0% misleading.
- **Size:** one case is 0.7 points. Small gaps between two models mean little.
- The set is only scored on, never tuned on. If the cases, prompt or scoring change, a new board
  starts, and old and new results are not compared.

## Reading a row

- **A row is exactly what was tested:** a hosted model (`model`), or one downloaded file (`file`:
  repository, revision and name). A file's score never stands in for its model or for another file.
- **`runs`** passes over the whole set. Counts are one per run, and each `_rate` is the average.
  Hosted models get at least three runs. A file may have one.
- **`settings.output`** says what held the answer to its shape: `schema` (the host's JSON schema),
  `grammar` (llama.cpp's grammar) or `free`. The schema does not limit how many lines are named, so
  most hosted invalid answers named more than three. The grammar does limit it, so compare
  `invalid` only between rows of one kind.
- **`differs_from_protocol`** is empty for most rows. `temperature_not_sent`: the model refuses the
  setting. `reasoning_on`: the model cannot turn hidden reasoning off, so it ran at its lowest
  effort, with extra output room for the thinking.
- **`cost_usd`** covers all runs, as billed, and is null when a price was not reported. Repeated
  runs can get a cached-prompt discount, so it is not a price per job.
  `seconds_p50` is a hosted call's median time. No speed is given for files: they ran on rented
  machines, which say nothing about your computer.
- **`answers_sha256`** names each run's private answers.

## Refresh

The board is re-run by its operator. The run reads the private logs, so it has no public workflow.

## License

The results are EvalRank's own, Apache-2.0.

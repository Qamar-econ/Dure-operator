# AI in Dure

Dure uses several small, purpose-built models that run offline on the market laptop's CPU. The
rule behind all of them: **AI reads what people mean and says it in plain words; every fact and number
comes from the market's own data by ordinary code.** No model invents a fact, sets a price or moves money.

## The models

| Job | Model | Where | Notes |
| --- | --- | --- | --- |
| Meaning of an SMS (offer, change, question, complaint …) | **Small AI**: Llama 3.2 3B Instruct with Dure's fine-tune v5, rev 1 (written v5.1 in file names and in the tables below; `Llama-Dure-reader-v51-3b-q4_k_m.gguf`; named with the "Llama" prefix the Llama 3.2 Community License asks for); the only Small AI Dure uses | separate model pack `Llama-Dure-small-ai-*.durepack` (about 2 GB) | optional; without it the intent model decides. Models that are not Dure's fine-tune (v4, the released Llama) are no longer loaded |
| Meaning, fast | **Intent model** (`ai/intent_model.json`) | built in | a small classifier; also the Small AI's second opinion |
| Numbers and exact replies | **Rules engine** (`ai/coffee_rules.py`, `ai/reader.py`) | built in | kg, sacks, prices, YES/NO; "1,200 kg" is 1200 |
| Numbers the rules miss, buyers' demand answers | **Number reader**: Qwen2.5-0.5B + Dure LoRA v3, Q8_0 | built-in pack | every value it returns must appear in the SMS |
| First-look grade from a photo | **Photo grader**: CLIP ViT-B/32 int8 ONNX + Dure heads v3 | built-in pack | advisory; the intake check decides the pay |
| Fair price baseline | `pricing.py`, `price_engine.py`, editable formula | code | shown with its working; not a model |
| Auction planner, Dure Mind | `ai/planner.py`, `brain.py` | code | rules over the market's data; proposes, never acts on money |

How a message is read (`ai/understand.py`):

1. Rules: amounts, prices, YES/NO, register, off-topic and instruction-injection guards.
2. Intent model: act and topic with a confidence.
3. Small AI: reads every message (`DURE_SMALL_AI_MODE=all`, the default) or only those the intent
   model is unsure about (`unsure`, below 0.75). The simulation uses `unsure` at ×480 and faster.
4. Cues: a few checks that combine the three (for example "why …?" with an amount is a question).

5. Scope: a question about coffee or Dure that fits none of Dure's topics (topic `other`, or an
   unsure guess) is not answered with a guess: it goes to the Dure officer word for word, and the
   farmer is told so. Anything unrelated gets a polite refusal and a pointer to **HELP**, a numbered
   menu of what Dure answers by itself (1 sell, 2 price, 3 my offer, 4 pickup, 5 payment, 6 weather,
   7 coffee care, 8 the officer).

### Assembled answers (v1.1): the model picks, Dure's texts answer

Since 12/30 every sentence a farmer receives is one Dure wrote. `dure/ai/answers.py` holds a fixed list of 37
answers: the 15 talk.py topics (this farmer's coffee, this week's prices and dates) and 22 rule cards from
`knowledge.py`, each with a sentence said to the farmer. For an SMS the picker returns up to three answer ids, the
farmer's feeling (none, worried, upset, confused, happy) and whether part of it is something no answer covers; Dure
puts the answers in one SMS (three at most, 480 characters), opens with a short line for a feeling, and sends the
left-over part to the officer.

Who picks:

| Picker | Clean picks, set 1 (60, used to tune the rules) | Set 2 (40, never used for tuning) |
|---|---|---|
| Rules only | 52 | 19 |
| v7.1 reader's topic only | 26 | 18 |
| Rules + reader's topic (used until v10) | 52 | 24 |
| v7.1 asked to pick, untrained (zero-shot) | 15 (9 s per message) | - |

A message passes when every question got one of its right answers and nothing else was picked. From v10 (trained on
this list: `tools/train/gen_v10.py`) the model picks; older readers never do (`answers.MODEL_FROM`). Score a model
with `python tools/eval_answers.py --model reader.gguf --set tools/train/test_answers_v10b.json`.

Why: in the v6-v9 tests (docs below, and the project plan) the model's own answers improved on the judge's score
(94 to 106 of 150) but not when read by hand; a third were still wrong or misleading, some the exact opposite of a
card ("your neighbour can sell through your number"), and neither the checker nor the fact verifier caught those.
Picking from a list is a reading task: a wrong pick is a wrong answer to a question, never a made-up rule, and it can
be scored against labels.

Free writing stays where a person reads it first: the officer's drafts (`ai.drafts`) and review mode.

### Grounded answers (v1.1, off by default since 12/30)

Questions, complaints, small talk, unclear texts and a question sent with an offer are answered by the Small AI
in its own words, from facts it must cite (`ai/converse.py`). Dure gathers the facts that could matter: the
farmer's coffee and money, Dure's answer for every topic the message touches (not only one), and rule cards
(`ai/knowledge.py`, written from the current settings). They are numbered F1, F2, ... and the model writes
grammar-constrained JSON: the facts it used, the SMS, whether it answered everything, and what it could not
answer. Before anything is sent Dure checks the SMS against the facts it cited:

- every number, day, date, time and name must be in a cited fact, and keep its meaning there ("the truck comes
  08:00" is refused when 08:00 is when buyers bid);
- it may not say Dure did something, admit a mistake, offer to look into something, promise a price, payment or
  refund, forecast prices or promise an officer call;
- plain SMS alphabet, at most 320 characters, no lot codes.

A reply that fails is sampled again (temperature 0.4, then 0.7, three tries in all); if none passes, Dure sends
its own text as before. A part the facts do not answer is never guessed: Dure adds its own line that the officer
will reply and raises a task. Offers, read-backs, prices, YES/NO, sales and payments keep Dure's fixed texts.

At the start of a pilot, `ai.review_replies` holds each grounded answer as a task ("Check Dure's answer"). The answer sits in
a box the operator can fix; **Send it** sends the box as it stands, **Don't send** leaves the reply to the operator.
`field_labels.py prefs` turns those decisions into preference pairs for training (an edit is the chosen answer, the
Small AI's draft the rejected one). `ai.converse = false` returns to v1.0 behaviour.

`tools/eval_converse.py` scores a model on 22 held-out messages (several questions at once, questions outside the
topics, worry, wrong premises, pushing for promises, hidden instructions) at two moments of a cycle.
`tools/train/gen_converse.py` builds the training data for this task and `tools/train/kaggle_v6.sh` trains Small
AI v6 (read + phrase + grounded answers). The Small AI now runs with a 2,048-token context.

The facts of an answer come from `talk.py` and the database. With a model that learned the phrase
task (v5), the Small AI then rewrites them to answer what the farmer actually asked
(`ai/phrase.py`). Its text is sent only if every number in it is in Dure's facts, it fits the plain
SMS alphabet and 320 characters; otherwise Dure's own text goes out. The message log shows which.
Offers, prices, YES/NO and payments keep their fixed texts.

## How they were measured

Small AI versions on the five hand-written English test sets, same computer, same code as the app
(every field must be right; 329 messages in all):

| Set | Intent model + rules | v4 | v5 | **v5.1** |
| --- | --- | --- | --- | --- |
| A `test_reader_v4` (151) | 89% | 93% | 93% | **144 (95%)** |
| B `test_reader_v4b` (40) | 95% | 92% | 92% | **36 (90%)** |
| C `test_reader_v4c` (40) | 88% | 92% | 95% | **38 (95%)** |
| v5 set (38: questions for the officer, minimum-price changes) | 92% | 68% | 92% | **35 (92%)** |
| Coverage set `test_reader_cov` (60, written after training) | 78% | 90% | 92% | **57 (95%)** |
| **All 329** | | 294 | 305 | **310** |

v5.1 is better than v5 on A, C and the coverage set, equal on the v5 set and one message behind on B
(one message is 2.5 points on a set of 40). The training notebook's own scorer, which runs the model
on a GPU, gave 315 of 329 for v5.1 against 310 for v5. All sets are written by the team, so they say
how well the model reads Dure's kind of message, not how farmers write. About 4 s a message on two
CPU cores.

| Test | Result | Honest note |
| --- | --- | --- |
| Small AI on fresh hand-written English test messages (`test_reader_v4c`) | 38 of 40 fully right (95%) | written by the team, not real farmers' texts; about 3.5 s a message on 2 CPU cores |
| Intent model + rules, same 40 messages | 35 of 40 (88%) after the retraining (was 30 of 40) | retrained with `intent_extra.tsv`; v4c was used to pick between two weightings, so it is no longer fully held out |
| Intent model + rules, `test_reader_v4` (151) and `v4b` (40) | 140/151 and 39/40 | unchanged |
| 151-message set, Llama 3.2 3B as released (few-shot, no fine-tune) | 69% alone, 91% as tie-breaker; intent model + rules 93% | so the untuned 3B is not used |
| Llama 3.2 1B LoRA fine-tune | scored below the intent model | not used |
| Number reader v3, farmer test 6 | 54 of 64 with rules (rules alone 50) | |
| Buyer demand answers, held-out 20 | model alone 19 of 20 | the rules were fixed after seeing two of them |
| Photo grader | advisory only | public photos, not Ermera samples |

Before a pilot, every reader needs testing on real SMS from the market, in English and Tetum.

## Model packs

Models ship as packs (`.durepack`): a plain zip with a manifest, the model files, a SHA-256 for every
file and the pack's own self-test (sample texts and photos). Nothing is encrypted and there is no
secret key, so anyone can download a pack, read the manifest, check it and build their own. On
Settings, AI the operator chooses a pack; Dure checks the fingerprints and the self-test before
switching and keeps the previous pack for rollback. To know a pack is the one Dure published, compare
its SHA-256 with `SHA256SUMS.txt` on the release page.

- Build a pack: `python tools/make_pack.py <name> OUT.durepack --small-ai model.gguf` (no key needed).
- The Windows build bundles the built-in pack from the `models` branch (Git LFS) with
  `tools/bundle_pack.py`. The Small AI pack is attached to a release by `attach-pack.yml`, which
  assembles it from the public manifest in `packaging/packs/` and the GGUF on a model-build
  release (`reader-v51-build`). There is no key or secret anywhere in the process.

## Training

`tools/train/` builds the training data and trains the readers;
`.github/workflows/train-reader.yml`, `convert-reader.yml` and `eval-reader.yml` train, convert to
GGUF and evaluate on GitHub runners or Kaggle. Fine-tuning the 3B needs a GPU (Kaggle T4); GitHub's
free runners have too little memory.

**v5 (one model, two tasks: read and phrase).** `tools/train/train_v5_gpu.py` lists the steps:
`gen_phrase_v5.py` takes real situations from the simulation and has a larger teacher model write the
SMS, keeping only those that pass the same check as at run time; `gen_reader_v5.py` adds the turns
market's messages (minimum changes, lot-coded answers, partly sold) and topic `other`;
`test_reader_v5.json` is a new hand-written test set. The baseline without the Small AI on it:
act 84%, all fields 76%. A v5 model replaces v4 only if it scores better on every test set.

**Learning from the field.** `tools/train/field_labels.py export dure.db` lists the real messages Dure
was least sure about (hand-offs, refusals, complaints, low confidence), text only. A person labels
them in a spreadsheet; `field_labels.py rows` turns them into training rows and a held-out test of
real messages. The model never changes itself: it improves through labelled data and a test it must
pass.

## Measured on a laptop

The Small AI runs with a 512-token context (its prompt is one SMS), about 170 MB less than before.
About 4.5 GB of memory with every model loaded (about 1 GB without the Small AI); the Small AI takes
about two seconds per message on four cores with AVX2. 16 GB of memory minimum (the grounded answers need the Small AI loaded with a 2,048-token context),
about 6 GB of free disk.

### Fact verifier (second check on grounded answers)

The first check is exact (numbers, days, names, words for actions and promises). It cannot see a sentence that adds
a rule or a reassurance in plain words, which is how the v6 and v7 Small AI went wrong ("your neighbour can sell
through your number", "the coffee will be kept safe"). A model pack can carry a small natural-language-inference
model (DeBERTa-v3 base, MIT licence, int8 ONNX, about 240 MB, under a second an answer on two cores) that reads each
sentence of a reply against the facts it cites; a sentence that does not follow makes the reply fall back to Dure's
own text. On v7 answers with a planted invented rule, false premise or reassurance it caught 68 of 72; it also
turns down about a third of faithful paraphrases, which then fall back (the safe side). Settings: `ai.verify_facts`.
Build it with `tools/export_nli.py`, put it in a pack with `tools/make_pack.py --verifier`. English only for now.

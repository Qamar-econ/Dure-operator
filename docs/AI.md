# AI in Dure

Dure uses several small, purpose-built models that run offline on the market laptop's CPU. The
rule behind all of them: **AI reads what people mean; the answer is built from the market's own
data by ordinary code.** No model writes a reply on its own, sets a price or moves money.

## The models

| Job | Model | Where | Notes |
| --- | --- | --- | --- |
| Meaning of an SMS (offer, change, question, complaint …) | **Small AI**: Llama 3.2 3B Instruct with Dure's fine-tune (`dure-reader-v4-3b-q4_k_m.gguf`) | separate model pack `dure-small-ai-*.durepack` (about 2 GB) | optional; without it the intent model decides |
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

The answer is then written by `talk.py` or `market.py` from the database.

## How they were measured

| Test | Result | Honest note |
| --- | --- | --- |
| Small AI on fresh hand-written English test messages (`test_reader_v4c`) | 38 of 40 fully right (95%) | written by the team, not real farmers' texts; about 3.5 s a message on 2 CPU cores |
| Intent model + rules, same 40 messages | 35 of 40 (88%) since v3.2 (was 30 of 40) | retrained with `intent_extra.tsv`; v4c was used to pick between two weightings, so it is no longer fully held out |
| Intent model + rules, `test_reader_v4` (151) and `v4b` (40) | 140/151 and 39/40 | unchanged |
| 151-message set, Llama 3.2 3B as released (few-shot, no fine-tune) | 69% alone, 91% as tie-breaker; intent model + rules 93% | so the untuned 3B is not used |
| Llama 3.2 1B LoRA fine-tune | scored below the intent model | not used |
| Number reader v3, farmer test 6 | 54 of 64 with rules (rules alone 50) | |
| Buyer demand answers, held-out 20 | model alone 19 of 20 | the rules were fixed after seeing two of them |
| Photo grader | advisory only | public photos, not Ermera samples |

Before a pilot, every reader needs testing on real SMS from the market, in English and Tetum.

## Model packs

Models ship as signed packs (`.durepack`): an Ed25519-signed manifest, a SHA-256 for every file
and the pack's own self-test (sample texts and photos). On Settings, AI the operator chooses a
pack; Dure checks the signature, the fingerprints and the self-test before switching and keeps the
previous pack for rollback.

- Build a pack: `tools/make_pack.py` (needs the private signing key, kept off the repository).
- The Windows build bundles the built-in pack from the `models` branch (Git LFS) with
  `tools/bundle_pack.py`. The Small AI pack is attached to a release by `attach-pack.yml`, which
  assembles it from the public signed manifest in `packaging/packs/` and the GGUF on the
  `reader-v4-build` release. No key goes to CI.

## Training

`tools/make_reader_data.py` and `tools/finetune_reader.py` build and train the reader data;
`.github/workflows/train-reader.yml`, `convert-reader.yml` and `eval-reader.yml` train, convert to
GGUF and evaluate on GitHub runners or Kaggle. Fine-tuning the 3B needs a GPU (Kaggle T4); GitHub's
free runners have too little memory.

## Measured on a laptop

The Small AI runs with a 512-token context (its prompt is one SMS), about 170 MB less than before.
About 4.5 GB of memory with every model loaded (about 1 GB without the Small AI); the Small AI takes
about two seconds per message on four cores with AVX2. 16 GB of memory recommended, 8 GB minimum,
about 6 GB of free disk.

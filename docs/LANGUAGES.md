# Adding a language

Dure was built for Timor-Leste (English and Tetum). The next market will likely speak an Indian or an African
language, so everything language-specific is kept in a few places. A new language is ready when each step below is
done; until the last step, farmers who write in it get Dure's own fixed texts and nothing the Small AI wrote.

| Part | Where | What to do |
|---|---|---|
| Fixed texts (offers, prices, YES/NO, payments) | `dure/messages.py` | Add a `TEXTS[<code>]` dictionary; a native speaker writes and checks every line. Missing keys fall back to English. |
| Reading by rules | `dure/ai/coffee_rules.py` (`LANGW`, number words) | Add the language's words for yes/no, numbers, kg/sack, sell/cancel, so the rules engine can tell the language and read plain offers. |
| Reading by the Small AI | `tools/train/gen_reader_v5.py`, `gen_v7.py reading` | Training rows written in the language (and the way people really type it: Latin letters, mixed with English). The labels stay the same JSON. |
| Grounded answers | `dure/ai/lang/<code>.py` | Copy `en.py`: the language's name and style line, day/month/time words with `CANON` (word -> the English word in the facts), and the patterns for claims Dure must not make (did something, promise, price forecast, officer will call, admits a mistake, speaks of "the farmer"), plus the two lines Dure adds itself. `hi.py` is a draft example. |
| Training data for answers | `tools/train/gen_v7.py translate`, `DURE_LANG=<code>` | Farmer messages in the language; the teacher answers from the same English facts; the same check (with the new pack) and judge (which also checks the language) filter them. |
| Test sets | `tools/train/test_reader_<code>.json`, held-out answer prompts | Written or checked by a native speaker, never trained on. |
| Switch it on | settings `languages` (crop profile) and `ai.converse_languages` | Add the code to `languages` when the fixed texts and reading pass; add it to `ai.converse_languages` only when the Small AI's answers in that language pass the judged test as well as English does. Start with `ai.review_replies` on. |

Notes:

- The facts the Small AI cites stay in English (`talk.py`, `knowledge.py`); it writes the reply in the farmer's
  language. Numbers, prices, codes and names are checked exactly in any language; day words are checked through
  `CANON`. The check that a number keeps its meaning ("08:00 is when buyers bid, not when the truck comes") compares
  words with the English facts, so it runs for English replies only for now: another language needs translated facts
  or a translated reply to compare.
- Scripts other than Latin (Devanagari, Ge'ez, Bengali ...) need Unicode SMS: 70 characters a part instead of 160,
  and `integrity.non_gsm` and the 320-character limit must be relaxed for that language. Many farmers type Hindi,
  Swahili or Hausa in Latin letters; start there.
- The base model matters more for a new language than any fine-tune: count tokens per SMS in the language (a model
  whose tokenizer splits Hindi into many pieces is slow and weak), and compare candidates on the language's test set
  before training (docs/ROADMAP.md, next base model).
- First Hindi test (v7 run, 12/2026): no Hindi training, 60 held-out prompts with the farmer's SMS translated into
  Hindi in Latin letters, scored by the Hindi check and the judge. See the v7 results in the PR.

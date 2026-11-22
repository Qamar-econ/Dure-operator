# Development

## Set up

```
python -m pip install -r requirements.txt          # everything, including the model runtimes
python -m pip install -r requirements-dev.txt      # pytest, pip-audit
```

Python 3.12 (CI) or 3.13. The dashboard is plain JavaScript and CSS in `dure/web/static/`: no
build step, reload the page after a change.

Useful options and environment variables:

| Setting | Effect |
| --- | --- |
| `--demo` | open in the simulation |
| `--no-window` | use the web browser instead of the app window |
| `--data-dir <dir>` | keep databases and settings somewhere else (one folder per test run) |
| `--port <n>` | default 8710 |
| `--profile coffee-tl` | crop profile for a new market (coffee only for now) |
| `DURE_NO_SMALL_AI=1` | do not load the 3B model (fast tests and runs) |
| `DURE_SMALL_AI_MODE=all\|unsure` | let the Small AI read every message, or only unsure ones |

## Tests

```
DURE_NO_SMALL_AI=1 python -m pytest -q       # about 4 minutes
```

`test_market.py` plays simulated weeks and the scenario playbook, `test_security.py` the attack
tests (sessions, CSRF, injection, PINs, rate limits), `test_planning.py` the Plan tab,
`test_price_formula.py` the formula parser (whitelist, no `eval`), `test_packaging.py` the build.
Reader evaluations are separate (`tools/eval_coffee_reader.py`, `tools/buyer/eval_buyer.py`).

## Branches

| Branch | Use |
| --- | --- |
| `main` | released code; every release is a tag `vX.Y.Z` on it |
| `models` | the built-in model pack (Git LFS) |
| `train-reader`, `convert-reader`, `eval-reader`, `kaggle-train` | reader training work |

`next` and `v3` are older development branches kept for history.

## CI workflows

| Workflow | Runs on | Does |
| --- | --- | --- |
| `build-windows.yml` | tag `v*`, or by hand with a version | tests, `pip-audit`, PyInstaller, window check, model pack (signature, fingerprints, self-test), both APKs, Inno Setup, `SHA256SUMS.txt`, and the GitHub release with `packaging/RELEASE_NOTES.md` as its text |
| `build-android.yml` | called by the Windows build, or by hand | builds Dure Relay and Dure Test Phone; signs with `DURE_KEYSTORE_B64`/`DURE_KEYSTORE_PASS` if set, else a debug key |
| `attach-pack.yml` | by hand | assembles the Small AI pack from the signed manifest and attaches it to a release |
| `train-reader.yml`, `convert-reader.yml`, `eval-reader.yml` | by hand | reader training, GGUF conversion, evaluation |

## Making a release

1. Update `CHANGELOG.md` and `packaging/RELEASE_NOTES.md` (the release page text, written for
   operators), and `versionName`/`versionCode` in both `android-*/app/build.gradle.kts`.
2. Commit to `main`, tag `vX.Y.Z` and push the tag. `build-windows.yml` builds and publishes.
3. If the Small AI pack changed, run `attach-pack.yml` for the new tag.

Keys never go into the repository or CI logs: the model-pack signing key and the Android keystore
are kept offline by the maintainer.

## Conventions

- Farmer-facing text: plain words, no lot codes, one clear thing to do (see `messages.py`).
- Every reply is built from the database; a model only decides what a message means.
- Money, prices and penalties go through `operator.request_approval`, never straight to the ledger.
- New columns go in `DB.migrate` so older databases keep working.

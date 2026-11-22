# Roadmap and deferred work

The prototype leaves out some things on purpose, so development stays fast. Each is written down
here with the method to use when it is picked up.

## Release integrity: checksums and signing

**Status: deferred for the prototype.** The build already writes `SHA256SUMS.txt` next to each
release, but nothing asks the user to check it, the installer is not code-signed and the phone apps
are signed with a throwaway debug key unless the signing secrets are set. Turn these on before a
pilot or any real operation.

1. **Checksums.** Keep `SHA256SUMS.txt` on every release (the `build-windows.yml` step
   *Fingerprint the installer*). Publish the same list outside GitHub (the project page or the
   operator's paper logbook). The operator checks the installer before installing:
   `Get-FileHash Dure-Setup-<v>.exe -Algorithm SHA256` in PowerShell, compared with the list.
   Add the check to the operator manual's installation chapter.
2. **Signed checksums.** Sign `SHA256SUMS.txt` with a release key kept offline (minisign or
   `ssh-keygen -Y sign`, Ed25519), publish the public key in this repository and on the project page,
   and attach `SHA256SUMS.txt.sig` to each release. CI never holds this key: the maintainer signs
   the list on their own machine after the build and uploads the signature.
3. **Windows code signing.** Buy an OV or EV code-signing certificate (or use Azure Trusted
   Signing). Sign `Dure.exe` and `Dure-Setup-*.exe` with `signtool sign /fd SHA256 /tr <timestamp
   server> /td SHA256` in `build-windows.yml`, using the certificate from a repository secret or a
   cloud HSM. This removes the "unknown publisher" warning.
4. **Android signing.** Create the release keystore once (`keytool -genkeypair -alg RSA -keysize 4096
   -validity 10000`), keep two offline copies, and set the repository secrets `DURE_KEYSTORE_B64`
   (base64 of the keystore) and `DURE_KEYSTORE_PASS`. `build-android.yml` then signs both APKs with
   it, so updates install over the previous version. Losing the key means users must uninstall
   before every update.
5. **Inside Dure.** The model packs are already Ed25519-signed and verified before use
   ([AI.md](AI.md#model-packs)); the same public-key check can verify an update before Dure
   offers to install it.

## Intake checker app

**Status: deferred.** A separate Android app for the intake point: the checker photographs a sack's
beans, enters weight and moisture, and the record goes to Dure by SMS, signed with a key held by the
paired intake phone, so a result cannot be forged from another number. Until then intake results are
entered on the dashboard only (an SMS inspection is refused on purpose).

Method: reuse the Test Phone's pairing (`pair.py`, a per-phone secret over USB), add an HMAC of the
record to the SMS, check it in `market.py` before accepting a result, and keep the photo for the
re-test of the sealed sample.

## Before a pilot

- Test every reader on real SMS from the market, in English and Tetum; switch Tetum on only after
  a Tetum speaker has checked the texts in `messages.py`.
- Confirm the farmer reputation values (+3 delivered, −10 no-show, −8 mismatch, −5 reused photo).
- Payments: the escrow is a ledger. A pilot needs a written manual transfer step (mobile money or
  cash), or an integration with a mobile-money API through the network allowlist.
- Run the Test Phone and Relay apps on the market's real phones for a full cycle.
- Decide whether weather enters the price formula.

## Later

- Other crops. Dure runs coffee in US dollars only; a crop is added as a profile in `dure/config.py`
  (`PROFILES`) and in `dure/planning.py` (`CROPS`). The earlier Zambian soybean pilot is kept only as a
  git history (removed in 3.2.1).
- An operator brain with more authority, one action type at a time, after shadow-mode scoring.

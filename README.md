# Dure model packs (build input)

Signed AI model packs (`.durepack`) that the Windows build puts inside the installer. Stored with Git LFS.
Each pack is signed with Dure's Ed25519 key; the build checks the signature with the public key inside Dure
and the fingerprint pinned in `.github/workflows/build-windows.yml` on the `next` and `main` branches.

| Pack | Reader | Photo grader |
|---|---|---|
| models-2026.11.1 | dure-coffee-reader-v3-q8_0.gguf (LoRA v3: farmer offers + buyer demand) | CLIP ViT-B/32 int8 + Dure heads v3 |

# Kronos project instructions

- This is Aaron's fork of shiyu-coder/Kronos; preserve its forecasting architecture and upstream examples.
- Follow the workstation instructions and standing GitHub authorization in the shared AI_Memory policy when available.
- Use the project-local `.venv`; keep models, caches, input data, and generated forecasts out of Git, except the four validated browser ONNX graphs explicitly requested under `browser/perchance/src/kronos-local/models/`.
- Launch the trial UI with `Start-Kronos.cmd`; bind only to localhost and keep debug mode disabled.
- Validate setup changes with `scripts/verify_setup.py` and relevant tests; predictions must use real model weights.
- Sample data is historical research data. Do not describe sample forecasts as live trading signals or profitability evidence.

## Workflow, notes and legal (added 2026-11-27)

- Offline checks: `python scripts/run_checks.py` (pytest and Node tests). Apple app: `cd apple && xcodegen generate`, then build the `KronosPhone` scheme for the simulator; a full device validation has not been done.
- Upstream code is MIT (`LICENSE`, ShiYu 2025); keep that notice.
- Git: run `git status --short` first, keep unrelated changes, make small scoped commits on `master` and push normal work. No routine pull requests, force-pushes, history rewrites or `git reset --hard` without asking.
- Log each change as one line in `CHANGES.md`: `YYYY-MM-DD · <AI> · <what changed>`.
- Project notes live in the Obsidian vault in `vault/` (open that folder as a vault). Add problems and ideas you find to `vault/Update Suggestions.md` and tick them off with the date when done.
- App Store: before a release, or any change to what data leaves the device, read `legal/APP_STORE_COMPLIANCE.md` and keep `legal/PRIVACY.md`, the usage strings and `PrivacyInfo.xcprivacy` true to the code.

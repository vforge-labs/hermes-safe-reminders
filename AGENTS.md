# Maintainer and agent instructions

This repository contains a standalone Hermes Agent plugin. Keep it installable by Hermes directly from the repository root.

## Invariants

- `plugin.yaml` and `__init__.py` stay at repository root.
- Never commit `$HERMES_HOME`, cron job stores, reminder payloads, profile configuration, IDs, tokens, or household-specific paths.
- The agent schema must not expose scripts, commands, paths, workdirs, providers, models, skills, toolsets, context chains, arbitrary delivery, or session attachment.
- Delivery remains fixed to the captured gateway origin.
- User text remains data in a `.txt` payload; never interpolate it into executable Python.
- Use synthetic IDs and payloads in tests.

## Verification

Run tests against both the pinned compatible Hermes commit and current upstream where possible. Set a disposable `HERMES_HOME` before Python imports Hermes cron modules.

# Contributing

Contributions are welcome, especially compatibility fixes for newer Hermes Agent releases and additional security-boundary tests.

## Ground rules

- Never include real reminder text, platform IDs, profile paths, tokens, job databases, or `$HERMES_HOME` contents in issues, fixtures, or commits.
- Preserve conversation ownership checks and fail-closed behavior.
- Do not expose arbitrary cron fields through the agent schema.
- Keep payload text separate from executable code.
- New execution paths need negative security tests as well as happy-path tests.

## Development setup

Clone this repository and a compatible Hermes Agent checkout:

```bash
git clone https://github.com/vforge-labs/hermes-safe-reminders

git clone https://github.com/NousResearch/hermes-agent
cd hermes-safe-reminders
python -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip pytest ruff
```

Run tests with Hermes on `PYTHONPATH` and a disposable profile home:

```bash
export PYTHONPATH="../hermes-agent"
export HERMES_HOME="$(mktemp -d)"
python -m pytest
ruff check .
```

The test process must receive `HERMES_HOME` before importing `cron.jobs`; cron path constants are resolved at import time.

## Pull requests

Include:

- summary and threat-model impact;
- Hermes commit(s) tested;
- tests added or updated;
- compatibility or migration notes;
- confirmation that fixtures contain synthetic data only.

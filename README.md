# Hermes Safe Reminders

A narrow, conversation-scoped reminder plugin for [Hermes Agent](https://github.com/NousResearch/hermes-agent).

It uses Hermes's durable cron scheduler internally without exposing unrestricted cron controls to the agent. New reminders deliver exact stored text through fixed launchers, so reminder delivery does not require an LLM call.

## Why

Hermes cron is deliberately powerful: jobs may select tools, scripts, models, workdirs, skills, delivery targets, and context chains. That is useful for automation agents, but excessive for a personal assistant that only needs to remember things.

This plugin presents one compressed `reminder` tool with seven actions:

- `create`
- `list`
- `update`
- `pause`
- `resume`
- `remove`
- `run`

## Security model

- Management is scoped to the current platform, chat, thread, and participant when available.
- Delivery is fixed to the conversation where the reminder was created.
- Reminder text is stored separately from executable code in mode-`0600` files.
- A fixed plugin launcher prints the payload; user text is never embedded in Python code.
- New reminders run with `no_agent=True` and therefore do not invoke an LLM.
- Jobs are pinned to `deliver="origin"`, empty skills/context, no provider override, no workdir, and `enabled_toolsets=["no_mcp"]`.
- The schema exposes no script, command, path, provider, model, toolset, workdir, context-chain, session-attachment, or arbitrary delivery fields.
- The unrestricted Hermes `cronjob` tool is **not** disabled automatically. Keep that toolset disabled on profiles intended to use reminders only.

This is a tool-level boundary inside the Hermes process, not an operating-system sandbox.

## Requirements

- Linux or another POSIX platform with meaningful file mode bits
- Python 3.11+
- Hermes Agent with the plugin API and cron modules used by this release

Version `0.1.0` was developed against Hermes Agent `0.18.2`, local build `v2026.7.7.2-1030-g75467998f`, and was tested locally against both that build and upstream commit `62e07223d630c122317d5bed3102d24bd1144976`.

Automated compatibility CI is tracked in [issue #1](https://github.com/vforge-labs/hermes-safe-reminders/issues/1) and must pass before the `v0.1.0` release is created.

The plugin imports Hermes internal cron APIs. Review compatibility notes before upgrading Hermes across major internal changes.

## Installation

```bash
hermes plugins install https://github.com/vforge-labs/hermes-safe-reminders
hermes plugins enable safe-reminders
```

Enable the `reminders` toolset for the desired gateway platform and leave `cronjob` disabled. A minimal profile fragment looks like:

```yaml
plugins:
  enabled:
    - safe-reminders

platform_toolsets:
  discord:
    - reminders

known_plugin_toolsets:
  discord:
    - reminders
```

Merge those entries with the profile's existing allowlists rather than replacing unrelated tools accidentally. Restart the affected gateway after changing plugins or toolsets.

For a reminder-only profile that must also contain legacy LLM-backed cron jobs, see [`docs/locked-down-profile.md`](docs/locked-down-profile.md).

## Usage

Natural-language requests are enough once the tool is enabled:

- “Remind me in 30 minutes to check the oven.”
- “Every Monday at 9am, remind me to submit my timesheet.”
- “List my reminders.”
- “Pause the grocery reminder.”

Schedules use Hermes cron formats:

- duration: `30m`, `2h`
- recurring phrase: `every 2h`, `every monday 9am`
- five-field cron: `0 9 * * *`
- ISO timestamp: `2026-07-27T12:00:00-05:00`

## Storage and recovery

The canonical scheduler remains Hermes cron:

- jobs: `$HERMES_HOME/cron/jobs.json`
- launchers and payloads: `$HERMES_HOME/scripts/reminders/`

Operators can inspect or repair jobs with the normal profile-scoped Hermes cron CLI. Plugin-managed launchers and payloads should be treated as a pair.

## Development

Tests must run with a disposable `HERMES_HOME` set **before** importing Hermes cron modules:

```bash
export PYTHONPATH=/path/to/hermes-agent
export HERMES_HOME="$(mktemp -d)"
python -m pytest -q
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the supported workflow.

## License

MIT. See [LICENSE](LICENSE).

Hermes Agent is an independent project by Nous Research. This community plugin is not an official Nous Research release.

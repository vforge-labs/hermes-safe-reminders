# Locked-down profile configuration

Plugin-managed reminders are already model-free (`no_agent=True`) and do not use agent tools. The following profile-level controls are defense in depth for profiles that also contain legacy LLM-backed cron reminders.

## Tool exposure

Enable `reminders` for the gateway platform and keep unrestricted `cronjob` disabled:

```yaml
plugins:
  enabled:
    - safe-reminders

platform_toolsets:
  discord:
    - clarify
    - reminders
    # other intentionally allowed toolsets

known_plugin_toolsets:
  discord:
    - reminders
```

## Legacy cron isolation

`no_mcp` is a resolver sentinel rather than a normal configurable toolset. A platform list containing only `no_mcp` may still recover implicit or credential-driven toolsets. Verify the effective resolver output rather than trusting configuration shape alone.

For a dedicated reminder profile, one defensive pattern is:

```yaml
platform_toolsets:
  cron:
    - clarify
    - no_mcp

known_plugin_toolsets:
  cron:
    - reminders

agent:
  disabled_toolsets:
    - kanban
```

Hermes's cron scheduler strips `clarify` through its mandatory denylist. `no_mcp` suppresses MCP injection. Disabling `kanban` prevents recovery of that gated toolset on installations where it is registered implicitly.

Do not apply the global `kanban` disablement to a profile that intentionally runs Kanban workers. In mixed-purpose profiles, prefer per-job isolation and inspect the current Hermes resolver behavior after upgrades.

## Verification targets

For the exact Hermes build in use, inspect:

- `hermes_cli.tools_config._get_platform_tools(config, "cron")`
- `cron.scheduler._resolve_cron_enabled_toolsets(job, config)`
- `cron.scheduler._resolve_cron_disabled_toolsets(config)`

The effective set for a reminder-only scheduled agent should be empty, and `no_mcp` should prevent MCP server tools from being appended.

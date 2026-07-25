# Security Policy

## Supported versions

Security fixes are applied to the latest release and the `main` branch.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting / Security Advisories for this repository. Do not open a public issue containing exploit details, tokens, reminder payloads, Discord identifiers, or private scheduler data.

Include:

- affected plugin and Hermes versions;
- whether the issue crosses conversation or participant boundaries;
- minimal reproduction steps using synthetic data;
- impact and any known mitigations.

## Security boundaries

This plugin narrows the agent-facing cron interface. It is not an operating-system sandbox and does not isolate a compromised Hermes process from the host account running Hermes.

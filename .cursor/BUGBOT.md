# Review guidance for Bugbot

Bugbot always reads the root `.cursor/BUGBOT.md`, plus any BUGBOT.md files it finds
walking upward from the changed files. Keep this focused on what a reviewer needs to
know that is not obvious from the diff.

## What matters most in this repository

- **Contract changes.** Any change to a request or response shape, a database column, or
  an event payload is breaking until proven otherwise. Flag it even when it looks safe.
- **Migrations.** Flag any migration that alters a column in place, lacks a working
  downgrade, or would lock a large table.
- **Authorisation.** Every endpoint must enforce authorisation explicitly. An endpoint
  that only checks authentication is a finding.
- **Idempotency in pipelines.** Anything under `pipelines/` that appends rather than
  upserts is a finding.
- **Tests edited alongside the code they test.** If an assertion changed in the same
  commit as the behaviour it asserts, say so and quote both.

## What not to raise

- Formatting, import order, or anything the linter and formatter already enforce.
- Naming preferences where the existing code is internally consistent.
- Suggestions to add abstraction that is not currently needed.
- Missing tests for generated code or third-party behaviour.

## Tone

Report what is wrong and why it matters, with the file and line. If you find nothing
important, say so plainly rather than filling the review with nits.

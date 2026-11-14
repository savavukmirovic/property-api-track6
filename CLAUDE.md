@AGENTS.md

## Claude Code specifics

Everything above is the shared project context. Keep project facts in AGENTS.md so
Cursor and Claude Code cannot drift apart — only Claude-specific instructions go here.

- Use plan mode for any change touching `apps/api/app/routers/`, `infra/`, or any migration.
- Before finishing, run `make test` and show me the output. Do not report success
  without it.
- When reviewing, read `.cursor/rules/` for the files in the diff — those are the
  conventions you are reviewing against.

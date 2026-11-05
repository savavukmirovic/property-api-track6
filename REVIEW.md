# Review guidance

<!-- Read by Anthropic's managed GitHub Code Review (Team/Enterprise). It is injected
     into every agent in the review pipeline at highest priority. Note that @import
     syntax is NOT expanded here, unlike CLAUDE.md — write it out in full. -->

## Priorities for this repository

1. **Contract changes.** Any change to a request shape, response shape, database column
   or event payload. Treat as breaking until the diff proves otherwise.
2. **Authorisation.** Every endpoint enforces authorisation explicitly, not just
   authentication. An endpoint that checks only "is logged in" is a finding.
3. **Migrations.** In-place column alterations, missing downgrades, and anything that
   would take a long lock on a large table.
4. **Pipeline idempotency.** Anything under `pipelines/` that appends rather than
   upserts on a business key.
5. **Weakened tests.** An assertion changed in the same commit as the behaviour it
   asserts. Always quote both sides.

## Out of scope

Formatting, import ordering, naming preferences, and suggestions to add abstraction that
is not currently needed. The linter owns the first two and the team owns the rest.

## Severity

Use Important only for things that would cause a real defect, outage, or security
problem. Everything else is a nit. A review with eleven Important findings is a review
nobody reads.

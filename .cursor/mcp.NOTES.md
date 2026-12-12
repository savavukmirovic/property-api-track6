# Notes on the MCP config

`mcp.json` does not support comments in strict JSON parsers. The `_comment` key in the
shipped file is ignored by Cursor, but if your tooling complains, delete it.

## Before you enable any of these

An MCP server is a dependency that runs on your machine with your credentials and sees
whatever you point it at. Review it the way you would review adding a package. Prefer
first-party servers from the vendor whose data they touch.

## postgres

`postgres-mcp` (crystaldba) is the maintained option. **The old
`@modelcontextprotocol/server-postgres` reference server has been archived — do not use
it**, regardless of what a tutorial says.

`--access-mode=restricted` is read-only with resource limits. `unrestricted` is full
read/write and belongs only on a local database you can afford to drop. Never point an
unrestricted server at a shared or production database.

Track 6 keeps the OCR text of property deeds in the local database, from the
`feat/deed-ocr` branch on. The `postgres` entry in `mcp.json` reads whatever database
`LOCAL_DATABASE_URI` names, which is usually that one. From that branch on, leave the
server off, or point `LOCAL_DATABASE_URI` at a database without deed text. Restricted
mode does not help: whatever the server reads goes to a hosted model. AGENTS.md has the
rule.

## aws

The AWS Labs servers are the official ones (github.com/awslabs/mcp). The API server
shells out to the AWS CLI, so it inherits whatever the named profile can do — which is
why the profile above is `readonly-dev` and not `default`. Create that profile
explicitly and scope it to the buckets and services you actually need.

There are also purpose-built servers worth knowing about: S3 Tables, CloudWatch (logs
and metrics), and Aurora Postgres.

## playwright

`--isolated` gives each session a clean browser profile, so a stray logged-in session
cannot leak into an automated run. Drop `--headless` when you want to watch it work.

## Managing servers

Settings → Features → Model Context Protocol. You can toggle a server off without
removing it, which is the right move for anything you only need occasionally.

Interpolation works in `command`, `args`, `env`, `url` and `headers`:
`${env:NAME}`, `${workspaceFolder}`, `${userHome}`, `${pathSeparator}`.

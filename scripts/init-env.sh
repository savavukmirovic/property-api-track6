#!/usr/bin/env bash
# make env: create .env, or complete it, without showing a value.
#
# - No .env: it starts as a copy of .env.example, and POSTGRES_PASSWORD gets a new random
#   value, since the example's is public. Only a new .env gets one: an existing database
#   was initialised with the password already in .env, set or not.
# - Each key this script generates (GENERATED) that is missing from .env, or set to
#   nothing, gets a new random value: 64 hex characters from /dev/urandom. A key with a
#   value is never changed, so a second run changes nothing.
# - .env is made readable by its owner only, and rewritten in place, so it keeps its owner
#   and the links to it (apps/api/.env, apps/agents/.env).
# - The folders the stack reads your documents from are created as you: Docker would
#   create a missing one as root.
#
# It prints key names, never values. Lines are matched as KEY=value from the start of the
# line, as Compose writes them.
#
# Environment (for tests): ENV_FILE (.env), ENV_EXAMPLE (.env.example), DATA_DIR (data).
set -euo pipefail
cd "$(dirname "$0")/.."

env_file=${ENV_FILE:-.env}
example=${ENV_EXAMPLE:-.env.example}
data_dir=${DATA_DIR:-data}
# The secrets this script owns. A branch that adds a service secret adds its key here.
generated=(AGENTS_API_TOKEN INTERNAL_API_TOKEN AUTH_SECRET)

say() { printf 'make env: %s\n' "$*"; }
random_value() { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

mkdir -p "$data_dir/deeds" "$data_dir/golden/ocr"

umask 077
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

created=0
if [[ -e $env_file ]]; then
  cat -- "$env_file" >"$work/env"
else
  [[ -f $example ]] || { say "$example is missing; cannot create $env_file" >&2; exit 1; }
  cat -- "$example" >"$work/env"
  created=1
fi

# has_value KEY: KEY's last line in the new file has a value (quotes and spaces aside).
has_value() {
  local line value found=1
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line == "$1="* ]] || continue
    value=${line#*=}
    value=${value//[[:space:]\"\']/}
    if [[ -n $value ]]; then found=0; else found=1; fi
  done <"$work/env"
  return "$found"
}

# put KEY: every KEY line gets a new random value, or one line is added at the end.
put() {
  local line value seen=0
  value=$(random_value)
  while IFS= read -r line || [[ -n $line ]]; do
    if [[ $line == "$1="* ]]; then
      printf '%s=%s\n' "$1" "$value"
      seen=1
    else
      printf '%s\n' "$line"
    fi
  done <"$work/env" >"$work/next"
  if ((seen == 0)); then printf '%s=%s\n' "$1" "$value" >>"$work/next"; fi
  mv -- "$work/next" "$work/env"
}

written=()
if ((created)); then
  put POSTGRES_PASSWORD
  written+=(POSTGRES_PASSWORD)
fi
for key in "${generated[@]}"; do
  if ! has_value "$key"; then
    put "$key"
    written+=("$key")
  fi
done

# No "--" after chmod: macOS chmod takes it for a file name.
if ((created == 0 && ${#written[@]} == 0)); then
  chmod go-rwx "$env_file"
  say "$env_file already has every generated key; no value changed"
  exit 0
fi
# Readable by its owner only before a secret is in it, then rewritten in place.
if ((created)); then : >"$env_file"; fi
chmod go-rwx "$env_file"
cat -- "$work/env" >"$env_file"
if ((created)); then say "created $env_file from $example"; fi
say "new random value for ${written[*]}"
